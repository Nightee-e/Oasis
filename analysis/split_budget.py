"""Capacity for a finite additional flow, with arbitrary phase and no extra waits."""
import csv
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage_envelope import BURST, NS, WIDTHS, ceildiv, window

P = 25_000_000
COUNT = 16


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def exact(events, p, step=P, count=COUNT, jitter=0):
    """Maximum bytes per extra charge. Old events fixed, new phase arbitrary."""
    require(p > 0 and step > 0 and count > 0 and jitter >= 0, "flow")
    require(all(events[j][0] <= events[j+1][0] for j in range(len(events)-1))
            and all(0 < n <= BURST for t, n in events), "baseline")
    answer = BURST
    for m in range(1, count+1):
        d = max(0, (m-1)*step-jitter)
        free = BURST + d//p - window(events, d)
        left = prior = total = 0
        best = None
        for end, size in events:
            total += size
            while left < len(events) and events[left][0] <= end-d:
                t, n = events[left]
                value = prior*p-t
                best = value if best is None else min(best, value)
                left += 1
                prior += n
            if best is not None:
                free = min(free, BURST+(end+best)//p-total)
        answer = min(answer, free//m)
    return max(-1, answer)  # -1 if the old events already need a wait


def bounds(base, step=P, count=COUNT, jitter=0):
    """Provable lower and upper bounds using only a public arrival summary."""
    require(base["wait_ns"] == 0 and base["min_Bps"] is not None, "already waiting")
    p = base["period_ns"]
    slow = ceildiv(NS, base["min_Bps"])
    require(slow >= p, "rate order")
    low, high = BURST, BURST
    for m in range(1, count+1):
        d = max(0, (m-1)*step-jitter)
        reserve = max(BURST-base["needed_burst"], d*(slow-p)//(p*slow))
        low = min(low, reserve//m)
        for w in base["windows"]:
            room = BURST+max(d, w["ms"]*10**6)//p-w["bytes"]
            high = min(high, room//m)
    require(0 <= low <= high, "contradictory summary")
    return low, high


def validate(row):
    first = row["first"]
    require(first["kib"] == row["sent"]["kib"] == row["c"], "rate")
    for key in ("first", "sent"):
        data = row[key]
        require(data["charged_bytes"] == first["charged_bytes"] and
                data["packets"] == first["packets"], "accounting mismatch")
    for data in (first, row["sent"], *row.get("replay", [])):
        p = ceildiv(NS, data["kib"]*1024)
        require(p == data["period_ns"], "rounding")
        x = data["peak_bytes"]*p-data["peak_span_ns"]
        require(ceildiv(x, p) == data["needed_burst"] and
                max(0, x-BURST*p) == data["wait_ns"], "peak identity")
        require((data["wait_ns"] == 0) == (data["delayed"] == 0) ==
                (data["min_Bps"] is not None and data["min_Bps"] <= data["kib"]*1024),
                "feasibility")
        require(tuple(w["ms"] for w in data["windows"]) == WIDTHS, "widths")
        previous = 0
        for w in data["windows"]:
            span = w["ms"]*10**6
            require(previous <= w["bytes"] <= data["charged_bytes"], "windows")
            require(w["slack"] == BURST+span//p-w["bytes"] and
                    w["bytes"]*p-span <= x, "window witness")
            previous = w["bytes"]
    for other in row.get("replay", []):
        for k in ("charged_bytes", "packets", "min_Bps"):
            require(first[k] == other[k], "replay changed input")
        require([w["bytes"] for w in first["windows"]] ==
                [w["bytes"] for w in other["windows"]], "changed peaks")


def load():
    docs = []
    for trial in ("split", "meter"):
        path = Path(__file__).with_name(f"handoff-{trial}-windows.jsonl")
        docs.append([json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()])
    return docs


def compare(rows):
    for row in rows:
        validate(row)
    require(len(rows) == 10, "expected ten runs")
    for side, seq in enumerate((rows[:5], rows[5:][::-1]), 1):
        require([r["switch"] for r in seq] ==
                ["Cut", "Overlap", "Split", "OldSilent", "NewSilent"], "order")
        cut, split = seq[0]["first"], seq[2]["first"]
        def peak(t):
            return next(w["bytes"] for w in t["windows"] if w["ms"] == 400)
        for ms in (0, 1, 4, 25):
            lo, hi = bounds(split, jitter=ms*10**6)
            yield dict(run=side, jitter_ms=ms, extra_total_B=split["charged_bytes"]-cut["charged_bytes"],
                       extra_peak400_B=peak(split)-peak(cut), guaranteed_B=lo, ceiling_B=hi)


def private(lines):
    """Read the existing Windows meter transcript locally. Never print event times."""
    from stage_envelope import audit
    pending = None
    results = []
    for line in lines:
        line = line.lstrip()
        if line.startswith("meter "):
            require(pending is None, "missing result")
            pending = json.loads(line[6:])
        elif line.startswith("{"):
            r = json.loads(line)
            require(pending is not None, "missing meter")
            if r["switch"] == "Split":
                require(r["mode"] == "D" and r["kib"][2] == 56, "unexpected case")
                trace = sorted(((t, n) for t, _, n in pending), key=lambda e: e[0])
                base = audit(trace, 56)
                for ms in (0, 1, 4, 25):
                    jitter = ms*10**6
                    lo, hi = bounds(base, jitter=jitter)
                    q = exact(trace, base["period_ns"], jitter=jitter)
                    require(lo <= q <= hi, "inconsistent bounds")
                    results.append(dict(total_B=base["charged_bytes"], jitter_ms=ms,
                                        guaranteed_B=lo, exact_B=q, ceiling_B=hi))
            pending = None
    require(pending is None and len(results) == 8, "incomplete split input")
    return results


if __name__ == "__main__":
    if sys.argv[1:] == ["--local"]:
        sys.stdin.reconfigure(encoding="utf-8-sig")
        output = private(sys.stdin)
    elif len(sys.argv) == 1:
        split, meter = load()
        for row in meter:
            validate(row)
        output = list(compare(split))
    else:
        raise SystemExit("python -IB analysis/split_budget.py [--local]")
    writer = csv.DictWriter(sys.stdout, fieldnames=list(output[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(output)
