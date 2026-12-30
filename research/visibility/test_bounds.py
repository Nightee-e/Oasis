"""Small independent oracles. Run python3 -B -m unittest -v in this directory."""

import itertools
import random
import unittest
from collections import Counter
from dataclasses import replace
from fractions import Fraction

from allocation import Optimum, Shortfall, solve, verify
from fairness import fair, verify_fair
from hotspot import check, capacity, groups, latest_schedule, raw_schedule


def exhaustive(upload, minimum, target, value, pinned):
    """Optimize over all possible subsets, without cuts, prices or threshold search."""
    best = None
    keys = list(value)
    for mask in range(1 << len(keys)):
        picked = {e for i, e in enumerate(keys) if mask & (1 << i)}
        if not pinned <= picked:
            continue
        sent = Counter(s for s, _ in picked)
        got = Counter(r for _, r in picked)
        if any(sent[s] > v for s, v in upload.items()):
            continue
        if any(not minimum[r] <= got[r] <= target[r] for r in target):
            continue
        score = (min(Fraction(got[r], target[r]) for r in target),
                 -len(picked), sum(value[e] for e in picked))
        if best is None or score > best:
            best = score
    return best


class AllocationTests(unittest.TestCase):
    def setUp(self):
        self.u = dict(A=1, B=1)
        self.d = dict(X=1, Y=1)
        self.w = dict(zip(itertools.product("AB", "XY"), (10, 9, 9, 1)))

    def test_greedy_trap_and_corrupt_certificate(self):
        opt = solve(self.u, self.d, self.w)
        self.assertEqual(opt.utility, 18)
        self.assertEqual(opt.selected, {("A", "Y"), ("B", "X")})
        self.assertTrue(verify(opt, self.u, self.d, self.w))
        greedy = replace(opt, utility=11, selected={("A", "X"), ("B", "Y")})
        self.assertFalse(verify(greedy, self.u, self.d, self.w))
        self.assertFalse(verify(replace(opt, upload_price={"A": -1, "B": 0}),
                                self.u, self.d, self.w))

    def test_cut_and_corrupt_certificate(self):
        edges = {e: w for e, w in self.w.items() if e[0] == "A"}
        cut = solve(self.u, self.d, edges)
        self.assertEqual(cut, Shortfall(frozenset("XY"), 2, 1))
        self.assertTrue(verify(cut, self.u, self.d, edges))
        self.assertFalse(verify(replace(cut, required=3), self.u, self.d, edges))

    def test_mandatory_and_invalid_inputs(self):
        keep = {("A", "X")}
        opt = solve(self.u, self.d, self.w, keep)
        self.assertEqual(opt.utility, 11)
        self.assertTrue(verify(opt, self.u, self.d, self.w, keep))
        for pins in [{("A", "X"), ("A", "Y")}, {("A", "Z")}]:
            with self.assertRaises(ValueError):
                solve(self.u, self.d, self.w, pins)
        with self.assertRaises(ValueError):
            solve({"A": 1}, {"A": 1}, {("A", "A"): 100})

    def test_same_room(self):
        nodes = "ABCD"
        values = {(s, r): 1 for s in nodes for r in nodes if s != r}
        budget = dict.fromkeys(nodes, 2)
        pins = {("A", "B"), ("B", "A")}
        result = solve(budget, budget, values, pins)
        self.assertTrue(verify(result, budget, budget, values, pins))
        self.assertEqual(result.utility, 8)

    def test_fairness_threshold(self):
        args = (dict(A=2, B=1), dict(X=1, Y=1), dict(X=2, Y=2), self.w)
        answer = fair(*args)
        self.assertEqual(answer.ratio, Fraction(1, 2))
        self.assertEqual(answer.allocation.utility, 19)
        self.assertEqual(len(answer.allocation.selected), 2)
        self.assertTrue(verify_fair(answer, *args))
        self.assertFalse(verify_fair(replace(answer, next_cut=None), *args))

    def test_all_two_by_two_graphs(self):
        # 16 topologies x 9 upload vectors x 4 target vectors.
        keys = list(self.w)
        for mask in range(16):
            values = {e: self.w[e] for i, e in enumerate(keys) if mask & (1 << i)}
            for u in itertools.product(range(3), repeat=2):
                upload = dict(zip("AB", u))
                for k in itertools.product((1, 2), repeat=2):
                    self.compare(upload, dict(X=0, Y=0), dict(zip("XY", k)), values, set())

    def test_seeded_three_by_three(self):
        rng = random.Random(20261230)
        for _ in range(400):
            upload = {s: rng.randrange(4) for s in "ABC"}
            target = {r: rng.randint(1, 3) for r in "XYZ"}
            minimum = {r: rng.randint(0, target[r]) for r in target}
            value = {(s, r): rng.randint(-10, 15) for s in upload for r in target if rng.random() < 0.7}
            possible = [e for e in value if upload[e[0]]]
            pinned = {rng.choice(possible)} if possible and rng.randrange(2) else set()
            self.compare(upload, minimum, target, value, pinned)

    def compare(self, upload, minimum, target, value, pinned):
        args = upload, minimum, target, value, pinned
        result = fair(*args)
        self.assertTrue(verify_fair(result, *args))
        best = exhaustive(*args)
        if best is None:
            self.assertIsNone(result.ratio)
            self.assertIsInstance(result.allocation, Shortfall)
        else:
            opt = result.allocation
            self.assertIsInstance(opt, Optimum)
            self.assertEqual((result.ratio, -len(opt.selected), opt.utility), best)


class HotspotTests(unittest.TestCase):
    def test_frontier(self):
        self.assertEqual([capacity(2, 3, g) for g in (1, 2, 3)], [14, 24, 26])
        self.assertEqual(list(groups(2, 3, 2)), [(2, 2), (4, 2), (12, 1)])
        raw = check(raw_schedule(2, 3, 12), 18, 2, 3)
        self.assertEqual((raw.raw_misses, raw.display_misses), (0, 20))

    def test_cold_start_and_gaps(self):
        for f in range(1, 4):
            for d in range(1, 7):
                self.assertEqual(capacity(f, d, 1), sum(f**i for i in range(1, d+1)))
                self.assertEqual(capacity(f, d, d), (1+f)**d - 1)
                for g in range(1, d+2):
                    n = capacity(f, d, g)
                    self.assertEqual(n, sum(a*b for a, b in groups(f, d, g)))
                    m = check(latest_schedule(f, d, g, 5*d), n, f, d, latest_forwarding=True)
                    self.assertLessEqual(m.peak_age, d)
                    self.assertLessEqual(m.longest_gap, g)
                    self.assertLessEqual(m.peak_sends, f)
                n = f * (1+f)**(d-1)
                self.assertEqual(check(raw_schedule(f, d, 5*d), n, f, d).raw_misses, 0)

    def test_replay_rejects_noncausal_and_overload(self):
        for schedule in [[[(0, 1, 0), (1, 2, 0)]], [[(0, 1, 0), (0, 2, 0)]]]:
            with self.assertRaises(ValueError):
                check(schedule, 2, 1, 1)
        self.assertEqual(check([[(0, 1, 0)], [(0, 1, 0)], []], 1, 1, 1).longest_gap, 3)
        self.assertEqual(check([[]], 1, 1, 1).peak_age, float("inf"))


if __name__ == "__main__":
    unittest.main()
