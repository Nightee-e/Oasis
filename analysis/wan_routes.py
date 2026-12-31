"""Summarize paired archives by actual machine, even for reversed host trials."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_timeline import events, load, quantile, require
from wan_segments import rank, segments


def by_machine(folder, trial):
    reports = []
    for name, role in (("mac", "mac"), ("windows", "win")):
        record, = load([folder / f"wan-{trial}-{name}.jsonl"])
        require(record["scope"] == "paired-iroh", "paired trials only")
        expected = role if trial != "time3" else {"mac": "win", "win": "mac"}[role]
        require(record["role"] == expected, "unexpected role or machine")
        reports.append(dict(record, role=role))
    return reports


def counters(timeline):
    if "metrics" not in timeline:
        return {}
    sends = {row[0]: row for row in timeline["sends"]}
    by_path = defaultdict(list)
    known = set()
    estimates = []
    for seq, before, after in timeline["metrics"]:
        require(seq in sends and seq not in known, "wrong metric sequence")
        known.add(seq)
        _, _, start, _, ack = sends[seq]
        for at, snapshot in ((start, before), (ack, after)):
            if snapshot is None:
                continue
            require(at is not None and len(snapshot) == 5 and
                    all(type(n) is int and n >= 0 for n in snapshot), "invalid path metric")
            path, rtt, lost, congestion, cwnd = snapshot
            by_path[path].append((at, lost, congestion, cwnd))
        if before is not None:
            estimates.append(before[1])
    require(known == set(sends), "incomplete metrics")
    increments = [0, 0]
    for records in by_path.values():
        records.sort()
        for prev, curr in zip(records, records[1:]):
            for i in (1, 2):
                require(curr[i] >= prev[i], "counter reset within path")
                increments[i-1] += curr[i]-prev[i]
    return dict(paths=len(by_path), samples=len(estimates),
                transport_p50_ms=rank(estimates, 50), transport_p95_ms=rank(estimates, 95),
                lost_delta=increments[0] if by_path else None,
                congestion_delta=increments[1] if by_path else None,
                min_cwnd=min((r[-1] for values in by_path.values() for r in values),
                             default=None))


def report(folder, trials, drift_ns):
    for trial in trials:
        reports = by_machine(folder, trial)
        samples = list(events(reports, drift_ns))
        directions = {(r["sender"], r["kind"]): r for r in segments(reports, drift_ns)}
        for data in reports:
            role = data["role"]
            poses = directions[role, "pose"]
            ack = directions[role, "receipt"]
            own = [e for e in samples if e["sender"] == role]
            rtt = [e["rtt_ns"] for e in own if e["rtt_ns"] is not None]
            yield dict(trial=trial, sender=role, planned=sum(p["planned"] for p in data["phases"]),
                       sent=len(own), seen=poses["observed"], ack=len(rtt),
                       relay=sum(p["send_path"].get("relay", 0) for p in data["phases"]),
                       ip=sum(p["send_path"].get("ip", 0) for p in data["phases"]),
                       ack50=sum(p["slot_ack_50ms"] for p in data["phases"]),
                       app_p50_us=quantile(rtt, 50), app_p95_us=quantile(rtt, 95),
                       max_launch_ns=max((e["launch_ns"] for e in own), default=None),
                       max_verify_ns=max((e["handle_ns"] for e in own if e["handle_ns"] is not None),
                                         default=None),
                       pose_lo_ns=poses["p50_lo_ns"], pose_hi_ns=poses["p50_hi_ns"],
                       receipt_lo_ns=ack["p50_lo_ns"], receipt_hi_ns=ack["p50_hi_ns"],
                       **counters(data["timeline"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", nargs="+")
    parser.add_argument("--drift-ns", type=int, default=10_000_000)
    args = parser.parse_args()
    rows = list(report(HERE, args.trials, args.drift_ns))
    names = list(dict.fromkeys(name for row in rows for name in row))
    writer = csv.DictWriter(sys.stdout, fieldnames=names, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
