"""Bound time spent with old poses, without assuming symmetric RTT or synchronized clocks."""
import argparse
import csv
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_routes import by_machine
from wan_timeline import events, require


def exposure(updates, limit_ns):
    """Updates are (receiver time, sequence, lower age, upper age) in ns."""
    require(type(limit_ns) is int and limit_ns >= 0, "invalid age limit")
    advances = []
    for at, seq, low, high in sorted(updates):
        require(0 <= low and (high is None or high >= low), "invalid age interval")
        if not advances or seq > advances[-1][1]:
            advances.append((at, seq, low, high))
    span = minimum = maximum = 0
    for prev, curr in zip(advances, advances[1:]):
        start, _, low, high = prev
        gap = curr[0]-start
        span += gap
        # At elapsed time x in this gap the last accepted pose has age d+x.
        minimum += gap - min(gap, max(0, limit_ns-low))
        maximum += gap if high is None else gap - min(gap, max(0, limit_ns-high))
    return dict(advances=len(advances), span_ns=span, stale_lo_ns=minimum, stale_hi_ns=maximum)


def profile(reports, drift_ns, limit_ns):
    records = list(events(reports, drift_ns))
    for sender, peer in (reports, reports[::-1]):
        role = sender["role"]
        received = {row[0]: row[1] for row in peer["timeline"]["reads"]}
        for phase in sender["phases"]:
            hz = phase["hz"]
            block = [r for r in records if r["sender"] == role and r["hz"] == hz]
            values = [(received[r["seq"]], r["seq"], r["out_lo_ns"], r["out_hi_ns"])
                      for r in block if r["received"]]
            row = exposure(values, limit_ns)
            span = row["span_ns"]
            yield dict(sender=role, phase=hz, planned=phase["planned"], sent=len(block),
                       seen=len(values), limit_ns=limit_ns, **row,
                       min_stale_pct=100*row["stale_lo_ns"]//span if span else None,
                       max_stale_pct=(100*row["stale_hi_ns"]+span-1)//span if span else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", nargs="+")
    parser.add_argument("--drift-ns", type=int, default=10_000_000)
    parser.add_argument("--limit-ns", type=int, default=50_000_000)
    args = parser.parse_args()
    rows = [dict(trial=trial, **r) for trial in args.trials
            for r in profile(by_machine(HERE, trial), args.drift_ns, args.limit_ns)]
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
