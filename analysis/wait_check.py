"""Count missed adjacent pairs and audit the bounded first-hop wait."""
from collections import Counter
import json
from pathlib import Path
import runpy
from statistics import mean

HERE = Path(__file__).resolve().parent
budget = runpy.run_path(str(HERE/"budget_check.py"))
timely = budget["audit"]["timely"]
STEP = 25_000_000


def classify(path):
    if not path:
        return "-"
    if path[0] is None:
        return "U"
    for code, stamp in zip("RFV", path[1:4]):
        if not timely(stamp):
            return code
    return "O"


def inspect(r):
    c, longest, gates = budget["check"](r)
    assert r["case"] in ("FX", "BX")
    paths = r["stage_path_ns"]
    waits = {(g,i): (t,end) for g,i,t,end in r.get("stage_wait_ns", [])}
    assert len(waits) == len(r.get("stage_wait_ns", []))
    enabled = r.get("stage_wait", False)
    assert enabled or not waits
    busy = {(g,i): t for g,i,h,t in r["stage_omissions_ns"] if h == 0}
    gaps = Counter()
    for i, lane in enumerate(zip(*paths)):
        codes = list(map(classify, lane))
        c.update(codes)
        forced = set()
        for g in range(159):
            jobs = [j for j in (g,g+1) if lane[j]]
            if len(jobs) == 1:
                forced.add(jobs[0])
            if all(codes[j] != "O" for j in jobs):
                c["pair_" + "".join(sorted(codes[j] for j in jobs))] += 1
                gaps[g] += 1
        assert forced == {g for g,p in enumerate(lane) if p and g != 0}
        c["required_repairs"] += sum(codes[g] != "O" for g in forced)
        prev = None
        for g,p in enumerate(lane):
            if not p:
                continue
            if (g,i) in waits or (g,i) in busy:
                assert prev is not None
                start = g*STEP
                earlier = lane[prev]
                ack = prev*STEP + earlier[4]
                assert earlier[4] >= 0
                if enabled:
                    assert (g,i) in waits
                    t, end = waits.pop((g,i))
                    if end is None:
                        assert (g,i) in busy and busy[g,i] >= max(t, STEP)
                    else:
                        assert t <= end < STEP and ack <= start+end and end <= p[0]
                        c["resumed"] += 1
                        c["resumed_timely"] += codes[g] == "O"
                else:
                    t = busy[g,i]
                assert 0 <= t <= 5_000_000_000-start
                c["adjacent_request"] += prev+1 == g
                c["previous_read"] += prev*STEP + earlier[1] <= start+t
                c["previous_ack_by_next"] += ack < start+STEP
            if p[0] is not None:
                assert p[4] is not None and p[4] >= p[0]
                c["first_response_over_40"] += p[4]-p[0] > 40_000_000
                prev = g
    assert not waits and c["O"] == c["timely_paths"]
    assert c["U"] == c["busy"] and c["required_repairs"] == 200 - c["O"]
    assert len(gaps) == 159 - c["pairs_with_both_routes"]
    assert sum(gaps.values()) == len(gaps) + c["missed_pairs"]
    c["gaps"] = len(gaps)
    return c, longest, gates


def report(batch):
    lines = (HERE/f"{batch}-observations.jsonl").read_text(encoding="utf-8").splitlines()
    rows = list(map(json.loads, lines))
    if batch == "wait":
        assert all(r["case"] == "FX" and type(r["stage_wait"]) is bool for r in rows)
        order = ("PW", "WP", "WP", "PW")
        labeled = [dict(r, case="W" if r["stage_wait"] else "P") for r in rows]
        budget["stage"]["feedback"]["check_split"](labeled, order, layout="B")
        changes = Counter()
        for trial in range(1, 5):
            p,w = sorted((r for r in rows if r["trial"] == trial), key=lambda r:r["stage_wait"])
            a, b = p["stage_path_ns"], w["stage_path_ns"]
            paths = Counter((classify(x), classify(y)) for left,right in zip(a,b)
                            for x,y in zip(left,right) if x)
            assert sum(paths.values()) == 200
            changes.update(paths)
            gains = sum(n for (x,y),n in paths.items() if x != "O" and y == "O")
            losses = sum(n for (x,y),n in paths.items() if x == "O" and y != "O")
            before, after = ({g for g,pair in enumerate(trace)
                              if any(classify(q) == "O" for q in pair)} for trace in (a,b))
            print(trial, "path gain/loss", gains, losses, "generation gain/loss",
                  len(after-before), len(before-after))
        print("paired paths", dict(changes))
    else:
        labeled = rows
    for label in (("P", "W") if batch == "wait" else ("BX", "FX")):
        subset = [r for r,tag in zip(rows, labeled) if tag["case"] == label]
        assert len(subset) == 4
        stats, longest, gates = zip(*(inspect(r) for r in subset))
        print(batch, label, "timely", [s["timely"] for s in stats],
              "gaps", [s["gaps"] for s in stats], "longest", longest,
              "source gated %", mean(z[0] for z in gates), dict(sum(stats, Counter())))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    report("fitted")
    report("wait")
