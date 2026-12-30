"""Recompute the 100-node Core observations using Python 3.9+ and the standard library."""
import json
from itertools import groupby
from pathlib import Path


# Friends, ordinary node B/s, relay B/s, intended sampling period (ms).
CASES = {
    "a": (4, 175000, 175000, 40), "b": (4, 32768, 32768, 40),
    "c": (4, 32768, 32768, 80), "d": (4, 32768, 175000, 80),
    "e": (1, 16384, 16384, 40), "f": (1, 16384, 175000, 40),
    "g": (4, 16384, 16384, 40), "h": (4, 16384, 16384, 80),
    "i": (4, 28672, 69632, 80), "j": (4, 28672, 69632, 40),
}
TRUTH = (0, 1, 1, 100, 33, 33, 34, 33, 33, 34, 33, 33)


def check(record):
    # In the role control K, the same ten upgraded budgets move to ordinary leaves.
    spec = CASES["j" if record["case"] == "k" else record["case"]]
    check_fields(record, spec)


def check_fields(record, spec):
    k, _, _, ms = spec
    assert tuple(record[key] for key in ("friends", "Bps", "relay_Bps", "period_ms")) == spec
    assert 0 <= record["accepted"] <= record["accepted"] + record["rate_limited"] <= record["planned"] == 600000//ms
    windows = record["windows_m_c_truth_seen"]
    assert len(windows) == 12
    for w, (m, c, truth, seen) in enumerate(windows):
        # Window 2 withholds the only yes vote. Window 3 withholds an entire relay.
        missing = {2: 1, 3: 10}.get(w, 0)
        assert truth == TRUTH[w] and 0 <= seen <= 100
        assert 0 <= c <= m <= 100-missing
        assert c <= truth-missing and m-c <= 100-truth
        assert c <= truth <= c+100-m
    obs = record["observations_frames_fresh_us_p95_us"]
    assert len(obs) == len(record["egress_bytes"]) == 100
    assert sum(o[0] for o in obs) <= k*record["accepted"]
    for frames, fresh, age in obs:
        assert 0 <= frames <= k*6000//ms and 0 <= fresh <= 5000000
        assert age is None or 0 <= age <= 6000000
        assert (fresh >= 4750000) == (age is not None and age <= 100000)
        if not frames:
            assert fresh == 0 and age is None


def totals(batch):
    windows = [w for r in batch for w in r["windows_m_c_truth_seen"]]
    obs = [o for r in batch for o in r["observations_frames_fresh_us_p95_us"]]
    fresh = [o[1]/50000 for o in obs]
    counted = sum(w[0] for w in windows)
    delivered = sum(w[3] for w in windows)
    joint = sum(w[0]*w[3] for w in windows)/(100*len(windows))
    print(batch[0]["case"], "total", counted, delivered, f"{joint:.2f}",
          f"{sum(fresh)/len(fresh):.3f}", f"{min(fresh):.3f}",
          sum(f >= 95 for f in fresh), sum(o[2] is None for o in obs))


def summarize(records):
    for row in records:
        check(row)
    print("case trial accepted/plan counted/1189 delivered/1200 influence% "
          "meanFresh% worstFresh% pass/100 noFiniteP95")
    for case in CASES:
        batch = [r for r in records if r["case"] == case]
        assert sorted(r["trial"] for r in batch) == [1, 2, 3]
        for r in batch:
            rows = r["windows_m_c_truth_seen"]
            obs = r["observations_frames_fresh_us_p95_us"]
            fresh = [o[1]/50000 for o in obs]
            print(case, r["trial"], f"{r['accepted']}/{r['planned']}",
                  sum(m for m, _, _, _ in rows), sum(n for _, _, _, n in rows),
                  f"{sum(m*n for m, _, _, n in rows)/1200:.2f}",
                  f"{sum(fresh)/100:.2f}", f"{min(fresh):.2f}",
                  sum(f >= 95 for f in fresh), sum(o[2] is None for o in obs))
        totals(batch)
    assert len(records) == 3 * len(CASES)


def checked_pairs(row):
    check(row)
    assert row["case"] in ("b", "j", "k")
    assert row["boost_leaves"] == (row["case"] == "k")
    assert 90*row["Bps"] + 10*row["relay_Bps"] == 100*32768
    return check_masks(row)


def check_masks(row):
    assert len(row["masks"]) == 12
    contributions, observations = [[] for _ in range(100)], [[] for _ in range(100)]
    distinct_pairs = 0
    for w, pair in enumerate(row["masks"]):
        m, c, _, r = row["windows_m_c_truth_seen"][w]
        assert all(len(x) == 25 and 0 <= int(x, 16) < 2**100 for x in pair)
        src, dst = [{i for i in range(100) if (int(x, 16) >> i) & 1} for x in pair]
        assert (len(src), len(dst)) == (m, r)
        if w == 2:
            assert 99 not in src
        if w == 3:
            assert all(i % 10 != 9 for i in src)
        yes = [set(), {99}, {99}, set(range(100))]
        expected = yes[w] if w < 4 else set(range((-w) % 3, 100, 3))
        assert len(expected & src) == c
        distinct_pairs += m*r - len(src & dst)
        for i in range(100):
            contributions[i].append(r if i in src else 0)
            observations[i].append(m if i in dst else 0)
    assert sum(map(sum, contributions)) == sum(map(sum, observations))
    # A nonzero weight on both sides of a window means this exact ordered pair
    # was included in the same result. Only enumerate this small 100-node trace.
    overlap = [sum(a > 0 and b > 0 for a, b in zip(src, dst))
               for i, src in enumerate(contributions)
               for j, dst in enumerate(observations) if i != j]
    assert sum(overlap) == distinct_pairs
    return contributions, observations, overlap


def check_roles(row):
    contributions, observations, overlap = checked_pairs(row)
    distinct_pairs = sum(overlap)
    print(row["case"], row["trial"], "distinct pairs %", round(distinct_pairs/1188, 3),
          "minimum windows", min(overlap), "uncovered ordered pairs", overlap.count(0))
    for label, scores in (("contribute", contributions), ("receive", observations)):
        for role, nodes in (("relays", scores[:10]), ("leaves", scores[10:])):
            totals = list(map(sum, nodes))
            longest = max((len(list(g)) for t in nodes for val, g in groupby(t) if val == 0), default=0)
            print(label, role, "minimum %", round(min(totals)/12, 3),
                  "never", totals.count(0), "longest zero run", longest)


def compare_layouts(rows):
    orders = ["00 10 11 01", "10 01 00 11", "01 11 10 00", "11 00 01 10"]
    assert [(r["trial"], r["layout"]) for r in rows] == [
        (t, key) for t, order in enumerate(orders, 1) for key in order.split()]
    print("round layout counted received minPairWindows uncoveredPairs "
          "minFresh% meanFresh% accepted egressBytes")
    for t in range(1, 5):
        results, freshness = {}, {}
        for row in rows[4*t-4:4*t]:
            key = row["layout"]
            root, others = map(int, key)
            assert row["case"] == "k" and row["leaders"] == [
                g + 50*(root if g == 0 else others) for g in range(10)]
            _, _, pairs = checked_pairs(row)
            windows = row["windows_m_c_truth_seen"]
            fresh = [o[1] for o in row["observations_frames_fresh_us_p95_us"]]
            freshness[key] = fresh
            results[key] = (sum(w[0] for w in windows), sum(w[3] for w in windows),
                            min(pairs), pairs.count(0), min(fresh)/50000, sum(fresh)/5000000,
                            row["accepted"], sum(row["egress_bytes"]))
            print(t, key, *results[key])
            for side, name in enumerate(("counted", "received")):
                sets = [int(mask[side], 16) for mask in row["masks"]]
                groups = [sum(1 << i for i in range(g, 100, 10)) for g in range(10)]
                present = [[bool(mask & bits) for bits in sets] for mask in groups]
                longest = max((len(list(run)) for seq in present
                               for ok, run in groupby(seq) if not ok), default=0)
                print(name, "nonempty windows by group", *map(sum, present), "max gap", longest)
        for a, b in (("00", "10"), ("01", "11"), ("00", "01"), ("10", "11"), ("00", "11")):
            diff = [new-old for old, new in zip(freshness[a], freshness[b])]
            worst = min(freshness[a])
            print(a, b, "fresher/same/older", sum(x > 0 for x in diff), diff.count(0),
                  sum(x < 0 for x in diff), "min change (pp)", min(diff)/50000,
                  "previous worst now (min %)",
                  min(y for x, y in zip(freshness[a], freshness[b]) if x == worst)/50000)
        print("interaction", *(round(d-b-c+a, 6) for a, b, c, d in
                                zip(*(results[k] for k in ("00", "10", "01", "11")))))


def check_phases(rows):
    order = [(1, "00"), (1, "01"), (2, "01"), (2, "00")]
    assert [(r["trial"], r["layout"], r["window"]) for r in rows] == [
        (t, layout, w) for t, layout in order for w in range(12)]
    for (t, layout), start in zip(order, range(0, 48, 12)):
        batch = rows[start:start+12]
        delays = []
        for w, row in enumerate(batch):
            leaf, up, down, seen = row["stages"]
            src, dst = row["groups"]
            assert len(src) == len(dst) == 10 and all(0 <= n <= 10 for n in src+dst)
            assert all(n == ok+late+missing for n, ok, late, missing in row["stages"])
            assert (leaf[0], up[0], down[0]) == (100-(w == 2), 10-(w == 3), 10)
            assert sum(src) <= leaf[1] and sum(dst) == seen[1] and seen[0] == 10*down[1]
            links = row["remote_ns"]
            assert len(links) == 9
            late = sum(end is not None and end > 125000000 for _, end in links)
            assert down[2:] == [late, sum(end is None for _, end in links)]
            for g, (call, end) in enumerate(links, 1):
                assert call >= 0 and (end is None or end >= call)
                if end is not None:
                    delays.append(end-call)
                assert dst[g] == (10 if end is not None and end <= 125000000 else 0)
        delays.sort()
        p95 = delays[(95*len(delays)+99)//100-1]
        print(t, layout, "received", sum(sum(r["groups"][1]) for r in batch),
              "remote observations", len(delays), "p95 ms", p95/1e6,
              "above 125 ms from call", sum(d > 125000000 for d in delays))


def check_split(rows, orders=("ABDC", "BCAD", "CDBA", "DACB"), layout=None):
    assert [(r["trial"], r["case"]) for r in rows] == [
        (t, case) for t, order in enumerate(orders, 1) for case in order]
    print("trial layout counted received complete minPairWindows uncoveredPairs "
          "minFresh% rootGated% rootRetry% slot10Gated% slot10Retry% "
          "rootCounted rootReceived joint jointNonRoot")
    for r in rows:
        key = layout or r["case"]
        split = key in "BDE"
        solo = key == "E"
        local_group = 10 if solo else (None if split else 0)
        assert r["boost_leaves"] == (key in "CD")
        assert r["root"] == 0 and r["leaders"] == [10 if split else 0, *range(1, 10)] + ([0] if solo else [])
        check_fields(r, (4, 28672, 69632 if key in "CD" else 28672, 40))
        _, _, pairs = check_masks(r)
        waits = r["elapsed_gated_retry_ns"]
        assert len(waits) == 100 and len(r["root_down"]) == 12
        for dt, gate, lag in waits:
            assert dt > 0 and min(gate, lag) >= 0 and gate+lag <= dt
        rows_seen = r["windows_m_c_truth_seen"]
        complete = 0
        for w, (local, remote, late, missing, skipped) in enumerate(r["root_down"]):
            assert min(local, remote, late, missing, skipped) >= 0
            assert local <= int(local_group is not None) and remote + late + missing <= 9 + int(split)
            assert local + remote + late + missing + skipped == len(r["leaders"])
            m, _, _, seen = rows_seen[w]
            dst = int(r["masks"][w][1], 16)
            groups = {10 if solo and i == 0 else i % 10 for i in range(100) if dst >> i & 1}
            assert len(groups - {local_group}) <= remote and (local_group in groups) <= local
            complete += m == 100 - {2: 1, 3: 10}.get(w, 0) and seen == 100
        fresh = [o[1] for o in r["observations_frames_fresh_us_p95_us"]]
        masks = [(int(a, 16), int(b, 16)) for a, b in r["masks"]]
        joint = {i for i in range(100) if fresh[i] >= 4750000}
        for w, (src, dst) in enumerate(masks):
            planned = {99} if w == 2 else set(range(9, 100, 10)) if w == 3 else set()
            joint = {i for i in joint if dst >> i & 1 and (src >> i & 1 or i in planned)}
        print(r["trial"], r["case"], sum(v[0] for v in rows_seen), sum(v[3] for v in rows_seen),
              complete, min(pairs), pairs.count(0), min(fresh)/50000,
              *(round(100*waits[i][j]/waits[i][0], 3) for i in (0, 10) for j in (1, 2)),
              sum(a & 1 for a, _ in masks), sum(b & 1 for _, b in masks),
              len(joint), len(joint - {0}))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O; checks require assertions")
    source = Path(__file__).with_name("feedback-observations.jsonl")
    summarize([json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()])
    roles = source.with_name("role-observations.jsonl")
    trials = [json.loads(line) for line in roles.read_text(encoding="utf-8").splitlines()]
    assert sorted((r["case"], r["trial"]) for r in trials) == [(k, t) for k in "bjk" for t in (1, 2, 3)]
    for row in trials:
        check_roles(row)
    for case in "bjk":
        totals([r for r in trials if r["case"] == case])
    layouts = source.with_name("placement-observations.jsonl")
    compare_layouts([json.loads(line) for line in layouts.read_text(encoding="utf-8").splitlines()])
    phases = source.with_name("phase-windows.jsonl")
    check_phases([json.loads(line) for line in phases.read_text(encoding="utf-8").splitlines()])
    split = source.with_name("split-observations.jsonl")
    check_split([json.loads(line) for line in split.read_text(encoding="utf-8").splitlines()])
    solo = source.with_name("solo-observations.jsonl")
    check_split([json.loads(line) for line in solo.read_text(encoding="utf-8").splitlines()],
                ("BE", "EB", "EB", "BE"))
