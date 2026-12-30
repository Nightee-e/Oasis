"""Partition per-path lateness and jointly audit 100-person stage records."""
from collections import Counter
import json
from pathlib import Path
import runpy

root = Path(__file__).resolve().parent
admit = runpy.run_path(str(root/"diamond_admission.py"))
DEFAULT = root.parents[1]/"analysis"/"stage-observations.jsonl"
LIMIT = 50_000_000
ALL = set(range(100))
NEAR = set(range(58, 66))


def need(test, message):
    if not test:
        raise ValueError(message)


def timely(x):
    return x is not None and 0 <= x <= LIMIT


def classify(path):
    """First absent/late milestone. Replies never determine timely delivery."""
    need(len(path) == 6, "path length")
    a, b, c, d, ack1, ack2 = path
    for i, t in enumerate(path[:4]):
        if t is not None:
            need(type(t) is int and t >= 0, "bad milestone")
            need(not i or (path[i-1] is not None and path[i-1] <= t), "clock reversal")
    for req, read, ack in ((a, b, ack1), (c, d, ack2)):
        if ack is not None:
            need(type(ack) is int and req is not None, "invalid reply")
            if ack < 0:
                need(-1-ack >= req, "failure before request")
            else:
                need(read is not None and ack >= read, "reply before read")
    for label, t in zip(("call", "relay", "forward", "viewer"), path[:4]):
        if t is None:
            return "missing_"+label
        if t > LIMIT:
            return "late_"+label
    return "ok"


def paths(r):
    trial, case = r["trial"], r["case"]
    order = int(trial % 2 == 0 and case != "N")
    plan = admit["schedule"](case, order)
    need(r["stage_swap"] == bool(order) and r["stage_rate"] == admit["MODES"][case], "roles")
    log = r["stage_path_ns"]
    need(len(log) == (0 if case == "N" else 160), "generation count")
    counts = Counter()
    windows = [[0]*8 for _ in range(4)]
    for g, pair in enumerate(log):
        need(len(pair) == 2, "path columns")
        flags = [0]*4
        for node, path in enumerate(pair, 61):
            need((path is not None) == bool(plan[node][g]), "unscheduled transmission")
            if path is None:
                continue
            counts[classify(path)] += 1
            counts["planned"] += 1
            counts["forwarded"] += path[2] is not None
            counts["expired_forward"] += path[2] is not None and path[2] > LIMIT
            counts["late_ack_on_time"] += timely(path[3]) and not all(map(timely, path[4:]))
            for i, stamp in enumerate(path[:4]):
                flags[i] += timely(stamp)
        for i, count in enumerate(flags):
            windows[i][g//20] += int(count > 0)
            counts["paths_"+str(i)] += count
        counts["duplicate"] += flags[3] == 2
    return counts, windows


def members(r):
    given, received = ALL.copy(), ALL.copy()
    need(len(r["masks"]) == 12, "need twelve windows")
    for w, (up, down) in enumerate(r["masks"]):
        excluded = {99} if w == 2 else set(range(9,100,10)) if w == 3 else set()
        masks = [int(s, 16) for s in (up, down)]
        need(all(0 <= m < 1 << 100 for m in masks), "mask overflow")
        a, b = ({i for i in ALL if m >> i & 1} for m in masks)
        need(not (a & excluded), "scheduled absence counted")
        given &= a | excluded
        received &= b
    full = r["observations_frames_fresh_us_p95_us"]
    active = r["stage_fresh_us"]
    need(len(full) == len(active) == 100, "device count")
    for (_, complete, _), (live, tail) in zip(full, active):
        need(0 <= live <= 4_000_000 and 0 <= tail <= 25_000, "duration outside window")
        need(live+tail <= complete <= live+tail+975_000, "overlapping duration totals")
    five = {i for i in ALL if full[i][1] >= 4_750_000}
    four = {i for i in ALL if active[i][0] >= 3_800_000}
    return dict(given=given, received=received, five=five, four=four,
                joint=given & received & five, active_joint=given & received & four)


def meter(r, rates=(admit["RATE"],)*4):
    # Clamp neither timestamp to a nominal boundary. The first clock precedes
    # the charge sample, the second follows it, so the larger span is conservative.
    samples = r["stage_meter"]
    need(len(samples) == 10 and all(len(s) == 4 for s in samples), "invalid sample grid")
    output = []
    need(len(rates) == 4, "need one egress rate per role")
    for series, rate in zip(zip(*samples), rates):
        need(series[0][1] == series[0][3] == series[0][4] == 0, "counter baseline")
        for j, end in enumerate(series):
            need(end[0] <= end[2], "sample clocks")
            for start in series[:j]:
                upper = admit["BUCKET"] + (end[2]-start[0])*rate//10**9
                need(start[2] <= end[0] and 0 <= end[1]-start[1] <= upper, "byte envelope")
                need(start[3] <= end[3] and start[4] <= end[4] and
                     end[3]+end[4]-start[3]-start[4] <= end[2]-start[2], "gate clocks")
        out = series[8]
        output.append((out[1], out[3], out[2]-series[0][2]))
    return output


def audit(rows):
    expected = [(t, c) for t, order in enumerate(admit["ORDER"], 1) for c in order]
    need([(r["trial"], r["case"]) for r in rows] == expected, "trial order")
    sets = {}
    for r in rows:
        need(r["Bps"] == 28672 and r["friends"] == 4 and r["period_ms"] == 40, "wrong load")
        need(r["root"] == 0 and r["leaders"] == [10]+list(range(1,10)), "wrong grouping")
        sets[r["trial"], r["case"]] = members(r)
    for case in "NSMD":
        group = [r for r in rows if r["case"] == case]
        results, windows = zip(*(paths(r) for r in group))
        totals = sum(results, Counter())
        timeline = [[sum(w[m][k] for w in windows) for k in range(8)] for m in range(4)]
        need(sum(timeline[3])+totals["duplicate"] == totals["ok"], "duplicate accounting")
        print(case, dict(totals))
        print("unique", [sum(x) for x in timeline], "relay/viewer by generation window", timeline[1], timeline[3])
        for title, subset in (("all",ALL), ("near",NEAR), ("other",ALL-NEAR)):
            data = [sets[t,case] for t in range(1,5)]
            joint = [item["joint"] & subset for item in data]
            prev = [sets[t,"N"]["joint"] & subset for t in range(1,5)]
            us = sum(r["stage_fresh_us"][i][0] for r in group for i in subset)
            print(title, "mean fresh pct", round(us/(160000*len(subset)), 6),
                  {k:sum(len(d[k]&subset) for d in data) for k in data[0]},
                  "N lost/gained", sum(len(a-b) for a,b in zip(prev,joint)),
                  sum(len(b-a) for a,b in zip(prev,joint)))
        for r in group:
            members_here = sets[r["trial"],case]
            print("round", r["trial"], "joint", len(members_here["joint"]),
                  "near joint", len(members_here["joint"] & NEAR),
                  "near fresh four", len(members_here["four"] & NEAR))
        for node, series in enumerate(zip(*(meter(r) for r in group)), 60):
            charged, gated, duration = zip(*series)
            print(node, "mean bytes", sum(charged)/4, "gated pct", round(100*sum(gated)/sum(duration), 3))


if __name__ == "__main__":
    audit(list(map(json.loads, DEFAULT.read_text(encoding="utf-8").splitlines())))
