from pathlib import Path
from runpy import run_path
from itertools import combinations, product
import csv
import random
import unittest

HERE = Path(__file__).resolve().parent
m = run_path(str(HERE / "room_roles.py"))


lanes = run_path(str(HERE / "room_lanes.py"))


def brute(roles, pools, f, w):
    """Enumerate domain and individual withdrawals. Try every remaining assignment."""
    nodes = [(d, mask) for d, (_, kinds) in enumerate(pools)
             for mask, n in kinds.items() for _ in range(n)]
    loss = 0
    for gone in combinations(range(len(pools)), min(len(pools), f)):
        eligible = [i for i, (d, _) in enumerate(nodes) if d not in gone]
        for withdrawn in combinations(eligible, min(w, len(eligible))):
            remaining = [nodes[i] for i in eligible if i not in withdrawn]
            best = 0
            for choices in product(*[[""] + list(mask) for d, mask in remaining]):
                if any(choices.count(r) > limit for r, limit in roles.items()):
                    continue
                if any(sum(bool(c) and d == j for c, (d, _) in zip(choices, remaining)) > cap
                       for j, (cap, _) in enumerate(pools)):
                    continue
                best = max(best, len(choices) - choices.count(""))
            loss = max(loss, sum(roles.values()) - best)
    return loss


class Roles(unittest.TestCase):
    def test_exhaustive_small_instances(self):
        rng = random.Random(824088)
        for _ in range(120):
            roles = {"A": rng.randrange(1, 4), "B": rng.randrange(1, 4), "I": 1}
            pools = [(rng.randrange(3), {}) for _ in range(3)]
            for i in range(rng.randrange(1, 7)):
                group = rng.choice(pools)[1]
                kind = rng.choice(("A", "B", "I", "AB", "BI", "AI", "ABI"))
                group[kind] = group.get(kind, 0) + 1
            nominal = brute(roles, pools, 0, 0)
            self.assertEqual(nominal, m["allocate"](roles, pools)[0])
            self.assertEqual(nominal, m["shortage"](roles, pools)[0])
            for f, w in ((0, 2), (1, 1), (2, 0)):
                self.assertEqual(brute(roles, pools, f, w), m["shortage"](roles, pools, f, w)[0])

    def test_hidden_overlap_and_quota(self):
        solve = m["solve"]
        pool = m["example"]
        self.assertEqual(solve(pool("overlap"), "split")["nominal_missing"], 10)
        for name, expected in (("capped", 5), ("spread", 0), ("concentrated", 3)):
            stats = solve(pool(name), "split", f=1, w=2)
            self.assertEqual(stats["worst_missing"], expected)
        self.assertEqual(solve(pool("split_only"), "joint")["nominal_missing"], 1)

    def test_aggregate_and_source(self):
        for layout, expected in (("split", 2_002_999_999), ("joint", 2_000_999_999)):
            n = sum(m["demand"](False, layout).values())
            special = sum(m["demand"](True, layout).values())
            self.assertEqual(n * 999999 + special + 1, expected)
        with (HERE / "room-roles.csv").open() as f:
            self.assertEqual(list(csv.reader(f)), [m["HEADER"]] +
                             [list(map(str, row)) for row in m["examples"]()])

    def test_all_choices_for_three_small_groups(self):
        for hits in product(range(5), repeat=3):
            for z in range(4):
                costs = list(lanes["budget"](hits, z, 3, 4))
                for k in range(4):
                    best = 10**8
                    for chosen in combinations(range(3), k):
                        needed = [3 if j in chosen else z for j in range(3)]
                        local = sum(min(sum(x < v for x in subset)
                                        for subset in combinations(range(4), n))
                                    for v, n in zip(hits, needed))
                        best = min(best, local)
                    self.assertEqual(costs[k], (best, best * 412 + sum(needed) * 596))

    def test_one_lane_alone_exceeds_the_port(self):
        public = 57_143_520
        remote = 1250 * 79 * 596
        forced = (56250 - 11 * 1250) * 412
        self.assertEqual(8 * (public + remote + forced), 1_068_068_160)
        with (HERE / "room-lanes.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 144)
        for row in rows:
            if row["shared"].startswith("lane"):
                self.assertLess(int(row["peak_groups"]), 1250)
                self.assertGreaterEqual(int(row["min_full_bps"]), 1_068_068_160)
        with self.assertRaises(ValueError):
            list(lanes["budget"]([91], 0))

    def test_bad_inventory(self):
        for pools in ([(1, {"AB": -1})], [(1, {"R": 1})], [(1, {"A": 10000})],
                      [(-1, {})], [(2, {"AA": 1})]):
            with self.assertRaises(ValueError):
                m["solve"](pools, "joint", True)


if __name__ == "__main__":
    unittest.main()
