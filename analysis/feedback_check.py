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


def check_roles(row):
    check(row)
    assert row["case"] in ("b", "j", "k")
    assert row["boost_leaves"] == (row["case"] == "k")
    assert 90*row["Bps"] + 10*row["relay_Bps"] == 100*32768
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
    print(row["case"], row["trial"], "distinct pairs %", round(distinct_pairs/1188, 3),
          "minimum windows", min(overlap), "uncovered ordered pairs", overlap.count(0))
    for label, scores in (("contribute", contributions), ("receive", observations)):
        for role, nodes in (("relays", scores[:10]), ("leaves", scores[10:])):
            totals = list(map(sum, nodes))
            longest = max((len(list(g)) for t in nodes for val, g in groupby(t) if val == 0), default=0)
            print(label, role, "minimum %", round(min(totals)/12, 3),
                  "never", totals.count(0), "longest zero run", longest)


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
