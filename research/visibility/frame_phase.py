"""All fixed refresh phases of a validated release trace, without rendering."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import runpy

release = runpy.run_path(str(Path(__file__).with_name("release.py")))
B = 1_000_000_000
RATES = (60, 72, 80, 90, 100, 120, 144)


def _sweep(pairs, threshold):
    """Min/max counts of gaps over threshold frames, and affected phase width."""
    changes = Counter({0: 0, B: 0})
    count = 0
    for start, q, r in pairs:
        if q > threshold:
            count += 1
        elif q == threshold and r:
            # One extra frame iff phase lies in [start, start+r) modulo B.
            end = start + r
            changes[start] += 1
            if end > B:
                count += 1
                end -= B
            changes[end] -= 1
    low, high, width = len(pairs), 0, 0
    points = sorted(changes)
    for left, right in zip(points, points[1:]):
        count += changes[left]
        low, high = min(low, count), max(high, count)
        if count:
            width += right - left
    return low, high, width


def phase_range(times, hz):
    """Times of successive writes in integer ns. Zero gaps do not count as updates."""
    if type(hz) is not int or hz <= 0:
        raise ValueError("need positive integer Hz")
    if any(type(t) is not int or t < 0 for t in times):
        raise ValueError("expected nonnegative integer timestamps")
    pairs = []
    for a, b in zip(times, times[1:]):
        if b < a:
            raise ValueError("clock regression")
        q, r = divmod(hz * (b-a), B)
        pairs.append((hz * a % B, q, r))
    limit = hz * release["D"] // B
    low, high, width = _sweep(pairs, limit)
    few, many, _ = _sweep(pairs, 0)
    # Across phases, the maximum pair gap takes at most two adjacent values.
    floor_max = max((q for _, q, _ in pairs), default=0)
    best, worst, _ = _sweep(pairs, floor_max)
    first = int(bool(times))
    return dict(hz=hz, writes=len(times), advances=[first+few, first+many],
                max_gap_frames=[floor_max+int(best > 0), floor_max+int(worst > 0)],
                limit_frames=limit, over_count=[low, high], over_width=width,
                first_ns=times[0] if times else None, last_ns=times[-1] if times else None)


def replay(path, rates=RATES):
    # The original checker enforces the complete trial order, both clocks,
    # generation IDs, arrival deadlines and one release per on-time generation.
    checked = list(release["check"](path))
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) != len(checked):
        raise ValueError("trace changed")
    for line, info in zip(lines, checked):
        record = json.loads(line)
        if record["version"] != 2:
            raise ValueError("need a version 2 trace with observed writes")
        reads = release["first_reads"](record["hops"])
        for policy in release["policies"](record["mode"]):
            ideal = release["ideal"](reads, policy)
            live = release["flatten"](record["batches"][policy], ideal)
            for clock, stamps in (("ideal", ideal), ("live", live)):
                for hz in rates:
                    yield dict(first=info["first"], case=info["case"], mode=info["mode"],
                               policy=policy, clock=clock, receipt_ok=info["receipt_ok"],
                               **phase_range(list(stamps.values()), hz))


def single_stop(rows):
    """Four separate trials per row, phase fixed within each, free between trials."""
    groups = defaultdict(list)
    for row in rows:
        if row["case"] in ("stop_A", "stop_B"):
            groups[row["hz"], row["mode"], row["policy"], row["clock"]].append(row)
    for (hz, mode, policy, clock), trials in groups.items():
        if len(trials) != 4:
            raise ValueError("need four single-stop trials per cell")

        def limits(key, combine):
            return [combine(t[key][index] for t in trials) for index in (0, 1)]

        yield dict(hz=hz, mode=mode, policy=policy, clock=clock,
                   writes=sum(t["writes"] for t in trials),
                   receipts_ok=sum(t["receipt_ok"] for t in trials),
                   advances=limits("advances", sum), over_count=limits("over_count", sum),
                   max_gap_frames=limits("max_gap_frames", max),
                   over_widths=[t["over_width"] for t in trials])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--hz", type=int, nargs="+", default=RATES)
    parser.add_argument("--single-stop", action="store_true", help="combine the four single stops")
    args = parser.parse_args()
    rows = replay(args.trace, dict.fromkeys(args.hz))
    for row in single_stop(rows) if args.single_stop else rows:
        print(json.dumps(row, separators=(",", ":")))
