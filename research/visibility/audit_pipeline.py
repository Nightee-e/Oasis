"""Audit the public end-to-end summaries. Integer nanoseconds, no network."""
import json
from pathlib import Path
from runpy import run_path
from collections import Counter

u = run_path(str(Path(__file__).with_name("pipeline_udp.py")))
require, dispatch, metrics = (u[k] for k in ("require", "dispatch", "metrics"))
COUNT, LIMIT, STEP, MS = (u[k] for k in ("COUNT", "LIMIT", "STEP", "MS"))
PLAY = u["spec"]["playout"]
DATA = Path(__file__).with_name("pipeline-mac.jsonl")


def audit(r):
    swap, busy, stop, mode = (r[k] for k in ("swap", "busy", "stop", "mode"))
    require(r.get('slots', 1) in (1, 2) and r.get('reserve', 0) in (0, 3), 'settings')
    require(len(r["arrivals"]) == COUNT and len(r["totals"]) == 2, "short batch")
    keys = ("timely", "copies", "covered", "empty", "received_p95_ms")
    out = dict(zip(keys, metrics(r)))
    plan, hits = [0, 0], [0, 0]
    writes = []
    previous = False
    for g, row in enumerate(r["arrivals"]):
        require(len(row) == 2, "endpoints")
        jobs = dict(dispatch(mode, g, swap))
        for t, value in enumerate(row):
            plan[t] += t in jobs
            if value is not None:
                require(t in jobs and type(value) is int and value >= jobs[t]*MS, "arrival before release")
                require(not u["stopped"](g, t, 5, stop), "withdrawn route arrived")
                hits[t] += 1
        if mode == "paced":
            arrived = min((v for v in row if v is not None), default=None)
            # Same release rule on the nanosecond clock, not rounded observations.
            when = PLAY(g, arrived, previous, LIMIT, MS, r.get('reserve', 0)*MS)
            previous = when is not None
            if previous:
                require(arrived <= when <= LIMIT, "release out of range")
                writes.append(g*STEP + when)
    require(plan == r["planned"], "planned totals")
    for t, totals in enumerate(r["totals"]):
        offered = r["offered"][t]
        require(9*plan[t] <= offered <= 99*plan[t], "offer count")
        require(hits[t] <= totals["read"] <= totals["sent"] <= offered, "path volume")
        require(0 <= totals["ack"] <= totals["read"] and
                totals["sent"]+totals.get("expired", 0) <= offered, "ack count")
        require(0 <= totals.get("stopped", 0) <= sum(u["stopped"](g, t, 5, stop)
                and t in dict(dispatch(mode, g, swap)) for g in range(COUNT)), "stop count")
    if mode == "paced":
        require(len(writes) == out["timely"] and len(writes) >= 2, "release count")
        gaps = [y-x for x, y in zip(writes, writes[1:])]
        require(min(gaps) > 0, "out of order")
        out["max_write_gap_ms"] = max(gaps)/MS
        out["max_90hz_frames"] = (max(gaps)*90+999_999_999)//1_000_000_000
    out.update({key: sum(lane.get(key, 0) for lane in r["totals"])
                for key in ("sent", "read", "ack", "expired", "stopped")})
    out["offered"] = sum(r["offered"])
    out["queued_at_end"] = out["offered"] - out["expired"] - out["sent"]
    return out


def report(path=DATA):
    rows = list(map(json.loads, path.read_text(encoding="utf-8").splitlines()))
    require([(r["swap"], r["busy"], r["stop"], r["mode"]) for r in rows] == u["cases"](), "order")
    require(all(r.get("slots", 1) == 1 and "writes" not in r for r in rows), "base settings")
    groups, counts = {}, Counter()
    for row in rows:
        key = row["busy"], "clear" if row["stop"] == -1 else "withdraw", row["mode"]
        findings = audit(row)
        groups.setdefault(key, []).append(findings)
        counts.update({k: v for k, v in findings.items() if type(v) is int})
    for key, subset in sorted(groups.items()):
        totals = [sum(r[k] for r in subset) for k in ("timely", "copies", "covered", "empty",
                  "offered", "sent", "read", "ack", "expired", "queued_at_end")]
        print(*key, len(subset), *totals, "p95", [r["received_p95_ms"] for r in subset],
              "max gap", max(r.get("max_write_gap_ms", 0) for r in subset))
    print(dict(counts))
    return groups


def extra_report(batch):
    plan = {"window": "window_cases", "play": "play_cases", "guard": "guard_cases"}[batch]
    path = DATA.with_name("pipeline-"+batch+"-mac.jsonl")
    rows = list(map(json.loads, path.read_text(encoding="utf-8").splitlines()))
    require(len(rows) == len(u[plan]()), "unexpected length")
    groups = {}
    for r, expected in zip(rows, u[plan]()):
        observed = tuple(r[k] for k in ("swap", "busy", "stop", "mode", "slots"))
        if batch != "window":
            observed += ("writes" in r,)
        if batch == "guard":
            observed += (r["reserve"],)
        else:
            require(r.get("reserve", 0) == 0, "unexpected reserve")
        require(observed == expected, "experimental order")
        require(len(r["peak"]) == 2 and all(0 < n <= r["slots"] for n in r["peak"]), "peak")
        counts = audit(r)
        key = r["slots"] if batch == "window" else r.get("reserve", 0)
        if batch != "window":
            counts.update(u["write_metrics"](r))
        groups.setdefault(key, []).append(counts)
    summary = {}
    for key, results in sorted(groups.items()):
        total = {}
        for field in results[0]:
            aggregate = max if field.startswith("max_") or field == "received_p95_ms" else sum
            total[field] = aggregate(item[field] for item in results if item[field] is not None)
        print(batch, key, len(results), total)
        summary[key] = total
    return summary


if __name__ == "__main__":
    report()
    for batch in ("window", "play", "guard"):
        extra_report(batch)
