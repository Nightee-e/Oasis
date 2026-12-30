"""Recheck 100-node feedback, friendship and the two-hop stage on one egress."""
from collections import Counter
from itertools import groupby
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
model = runpy.run_path(str(HERE.parent/"research"/"visibility"/"diamond_admission.py"))
feedback = runpy.run_path(str(HERE/"feedback_check.py"))
LIMIT = 50_000_000


def recovery(offsets):
    """Compare ordered delivery and independently usable snapshots on the same reads."""
    ready = ordered = gaps = tail = 0
    first_miss = restart = None
    for g, delay in enumerate(offsets):
        start = g * 25_000_000
        ready = max(ready, start + delay if delay is not None else float("inf"))
        ordered += ready <= start + LIMIT
        if delay is None or delay > LIMIT:
            if first_miss is None:
                first_miss = g
            tail += 1
        elif tail:
            if restart is None:
                restart = g
            gaps += 1
            tail = 0
    return ordered, first_miss, restart, gaps, tail


def inspect(row):
    case = row["case"]
    admission = case in "ORQX"
    mode = "M" if admission else case
    rate = model["MODES"][mode]
    swap = rate > 0 and row["trial"] % 2 == 0
    assert row["stage_swap"] == swap and row["stage_rate"] == rate
    plan = model["schedule"](mode, int(swap))
    if row.get("stage_table") in ("M", "T", "J"):
        assert mode == "M"
        plan = {61: [0]*160, 62: [0]*160}
        for j in range(200):
            plan[61 + ((j % 2) ^ swap)][4*j//5] = 1
    omissions = {}
    cap = 2 if row.get("stage_two_pending") else 1
    if admission:
        assert row["stage_expire"] == (case in "RX")
        assert cap == 1 or case == "X"
        assert row["stage_one_pending"] == (case in "QX" and cap == 1)
        for g, lane, hop, stamp in row["stage_omissions_ns"]:
            assert lane in (0, 1) and hop in (0, 1, 2) and (g, lane+61) not in omissions
            assert 0 <= stamp <= 5_000_000_000-g*25_000_000
            omissions[g, lane+61] = hop, stamp
    prior = {61: [], 62: []}
    paths = row["stage_path_ns"]
    assert len(paths) == (160 if rate else 0)
    count = Counter()
    seen = []
    for g, pair in enumerate(paths):
        assert len(pair) == 2
        n = 0
        started = False
        for lane, path in enumerate(pair, 61):
            assert plan[lane][g] == int(path is not None)
            if path is None:
                continue
            count["planned"] += 1
            a, b, c, d, reply1, reply2 = path
            omitted = omissions.pop((g, lane), None)
            stopped = lane == row.get("stage_pause_relay") and 24 <= g < 40
            assert (stopped and b is not None) == (omitted is not None and omitted[0] == 2)
            if omitted is not None:
                hop, stamp = omitted
                if hop == 0:
                    assert case in "QX" and len(prior[lane]) == cap and path == [None]*6
                    count["busy"] += 1
                    count["busy_before_reply"] += min(prior[lane]) > g*25_000_000 + stamp
                else:
                    assert case in "RX" and b is not None and b <= stamp
                    assert c is None and d is None and reply2 is None
                    assert stopped or stamp > LIMIT
                    count["paused" if stopped else "expired"] += 1
            if admission:
                assert (a is None) == (omitted is not None and omitted[0] == 0)
                assert (b is not None and c is None) == (omitted is not None and omitted[0] in (1, 2))
                if case in "RX":
                    assert c is None or c <= LIMIT
                if case in "QX" and a is not None:
                    prior[lane] = [end for end in prior[lane] if end > 25_000_000*g + a]
                    assert len(prior[lane]) < cap
                    end = reply1 if reply1 is not None else 6_000_000_001
                    prior[lane].append(25_000_000*g + (end if end >= 0 else -end-1))
            assert all(t is None or 0 <= t <= 5_000_000_000-g*25_000_000 for t in path[:4])
            for prev, curr in zip(path, path[1:4]):
                assert curr is None or (prev is not None and prev <= curr)
            for sent, read, status in ((a, b, reply1), (c, d, reply2)):
                if status is not None:
                    if status >= 0:
                        assert read is not None and status >= read
                    else:
                        assert sent is not None and -1-status >= sent
                        count["errors"] += 1
            count["first_calls"] += a is not None
            started |= a is not None
            count["forwarded"] += c is not None
            count["late_calls"] += c is not None and c > LIMIT
            count["first_by_50"] += b is not None and b <= LIMIT
            count["observed"] += d is not None
            count["acks"] += sum(x is not None and x >= 0 for x in path[4:])
            if d is not None and d <= LIMIT:
                n += 1
                count[f"via_{lane}"] += 1
        seen.append(n > 0)
        count["unsent"] += not started
        count["timely_paths"] += n
        count["both"] += n == 2
    assert not omissions
    count["timely"] = sum(seen)
    assert count["timely"] + count["both"] == count["timely_paths"]
    longest = max((len(list(block)) for ok, block in groupby(seen) if not ok), default=0)
    count["missed_pairs"] = sum(not a and not b for a, b in zip(seen, seen[1:]))
    meter = row["stage_meter"]
    assert len(meter) == 10 and all(len(s) == 4 for s in meter)
    for samples in zip(*meter):
        assert samples[0][1] == samples[0][3] == samples[0][4] == 0
        for a, b in zip(samples, samples[1:]):
            assert a[0] <= a[2] <= b[0] <= b[2] and a[1] <= b[1]
            assert a[3] <= b[3] and a[4] <= b[4] and b[3]+b[4]-a[3]-a[4] <= b[2]-a[2]
    fresh = row["stage_fresh_us"]
    assert len(fresh) == 100
    for (active, tail), (_, full, _) in zip(fresh, row["observations_frames_fresh_us_p95_us"]):
        assert 0 <= active <= 4_000_000 and 0 <= tail <= 25_000
        assert active+tail <= full <= active+tail+975_000
    masks = [(int(x, 16), int(y, 16)) for x, y in row["masks"]]
    for i in range(58, 66):
        # All eight are eligible in every window except rank 59 in window 3.
        counted = all(a >> i & 1 or (i == 59 and w == 3) for w, (a, _) in enumerate(masks))
        received = all(b >> i & 1 for _, b in masks)
        passing = row["observations_frames_fresh_us_p95_us"][i][1] >= 4_750_000
        count["near_joint"] += counted and received and passing
        count["near_fresh"] += fresh[i][0] >= 3_800_000
    return count, longest


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    for batch, order in (("stage", model["ORDER"]), ("admission", ("ORXQ", "RQOX", "QXRO", "XOQR"))):
        lines = (HERE/f"{batch}-observations.jsonl").read_text(encoding="utf-8").splitlines()
        rows = [json.loads(line) for line in lines]
        feedback["check_split"](rows, order, layout="B")
        for case in order[0]:
            group = [r for r in rows if r["case"] == case]
            counts, runs = zip(*(inspect(r) for r in group))
            print(case, "on time per trial", [c["timely"] for c in counts],
                  "longest missing per trial", runs, "totals", dict(sum(counts, Counter())))
            if batch == "admission":
                print(case, "ordered, first miss, first snapshot restart, closed gaps, missing tail")
                for row in group:
                    reads = [min((p[3] for p in pair if p and p[3] is not None), default=None)
                             for pair in row["stage_path_ns"]]
                    print(row["trial"], recovery(reads))
