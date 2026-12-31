"""Offline check of a single shared egress. CSV on stdin, aggregates on stdout."""
import csv
import json
import sys

NS = 1_000_000_000
BURST = 2048
WIDTHS = (0, 1, 8, 25, 50, 100, 250, 400, 1000)


def ceildiv(n, d):
    return (n+d-1)//d


def read(lines):
    reader = csv.reader(lines, strict=True)
    if next(reader, None) != ["first_ns", "sent_ns", "bytes"]:
        raise ValueError("expected first_ns,sent_ns,bytes")
    rows = []
    for i, fields in enumerate(reader, 2):
        if len(fields) != 3 or any(not s.isascii() or not s.isdecimal()
                                   or len(s) > 20 for s in fields):
            raise ValueError(f"invalid row {i}")
        first, sent, size = map(int, fields)
        if not (first <= sent < 2**64 and 1 <= size <= BURST):
            raise ValueError(f"invalid value at row {i}")
        rows.append((first, sent, size))
    if not rows:
        raise ValueError("missing packets")
    return rows


def window(trace, width):
    left = used = high = 0
    for end, n in trace:
        used += n
        while end - trace[left][0] > width:
            used -= trace[left][1]
            left += 1
        high = max(high, used)
    return high


def peak(trace, period):
    """Subtract the smallest prefix cost before each right endpoint."""
    best = prefix = before = 0
    for at, size in trace:
        offset = prefix * period - at
        if not prefix or offset <= before:
            before, start, base = offset, at, prefix
        prefix += size
        cost = prefix * period - at - before
        if cost > best:
            best, span, size_at_peak = cost, at-start, prefix-base
    return best, span, size_at_peak


def minimum_rate(trace):
    lo, hi = 0, NS+1
    while hi-lo > 1:
        p = (lo+hi)//2
        if peak(trace, p)[0] <= BURST*p:
            lo = p
        else:
            hi = p
    return ceildiv(NS, lo) if lo else None


def audit(trace, kib):
    """trace must be sorted by time. Original CSV order breaks ties."""
    p = ceildiv(NS, 1024*kib)
    work, span, size = peak(trace, p)
    delayed = finish = worst = 0
    for at, n in trace:
        finish = max(finish, at) + n*p
        wait = finish - at - BURST*p
        delayed += int(wait > 0)
        worst = max(worst, wait)
    if worst != max(0, work - BURST*p):
        raise ValueError("inconsistent FIFO check")
    windows = []
    for ms in WIDTHS:
        used = window(trace, ms*10**6)
        windows.append(dict(ms=ms, bytes=used, slack=BURST+ms*10**6//p-used))
    return dict(kib=kib, period_ns=p, charged_bytes=sum(n for _, n in trace),
                packets=len(trace), peak_bytes=size, peak_span_ns=span,
                needed_burst=ceildiv(work, p), delayed=delayed,
                wait_ns=worst, min_Bps=minimum_rate(trace), windows=windows)


def report(rows, kib):
    if not 1 <= kib <= NS//1024:
        raise ValueError("expected a positive integer KiB/s up to 976562")
    result = dict(observed_max_ns=max(b-a for a, b, _ in rows))
    for i, key in enumerate(("first", "sent")):
        trace = sorted(((r[i], r[2]) for r in rows), key=lambda x: x[0])
        result[key] = audit(trace, kib)
    return result


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdecimal():
        raise SystemExit("python -IB analysis/stage_envelope.py 56 < trial.csv")
    try:
        sys.stdin.reconfigure(encoding="utf-8-sig")
        print(json.dumps(report(read(sys.stdin), int(sys.argv[1])), separators=(",", ":")))
    except (ValueError, csv.Error) as exc:
        raise SystemExit(str(exc))
