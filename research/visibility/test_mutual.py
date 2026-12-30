"""Independent exhaustive checks for mutual visibility and unbiased rotation."""

import itertools
import unittest
from collections import Counter

from allocation import solve, Optimum
from mutual import mutual, round_partner


def subsets(edges):
    for k in range(len(edges) + 1):
        for e in itertools.combinations(edges, k):
            yield set(e)


def valid(selected, lower, upper, candidates, required):
    degree = Counter(x for e in selected for x in e)
    return (required <= selected <= candidates
            and all(a <= degree[i] <= b for i, (a, b) in enumerate(zip(lower, upper))))


class MutualTests(unittest.TestCase):
    def test_directed_cycle_not_a_pairing(self):
        e = set(itertools.combinations(range(3), 2))
        values = {arc: 1 for i, j in e for arc in [(i, j), (j, i)]}
        one = dict.fromkeys(range(3), 1)
        self.assertIsInstance(solve(one, one, values), Optimum)
        self.assertIsNone(mutual([1]*3, [1]*3, e))
        self.assertGreaterEqual(len(mutual([1]*3, [2]*3, e, {(0, 1)})), 2)

    def test_all_interval_choices_three_devices(self):
        bounds = list(itertools.combinations_with_replacement(range(3), 2))
        cases = 0
        for candidates in subsets(list(itertools.combinations(range(3), 2))):
            for pins in subsets(candidates):
                for intervals in itertools.product(bounds, repeat=3):
                    lower, upper = zip(*intervals)
                    self.compare(lower, upper, candidates, pins)
                    cases += 1
        self.assertEqual(cases, 5832)

    def test_four_devices(self):
        for edges in subsets(list(itertools.combinations(range(4), 2))):
            for lower in itertools.product((0, 1), repeat=4):
                for upper in [(1, 1, 1, 1), (1, 2, 3, 1)]:
                    self.compare(lower, upper, edges, set())
        self.assertIsNone(mutual([0, 0], [1, 1], set(), {(0, 1)}))

    def compare(self, lower, upper, candidates, required):
        args = (lower, upper, candidates, required)
        answer = mutual(*args)
        possible = any(valid(s, *args) for s in subsets(candidates))
        self.assertEqual(answer is not None, possible, args)
        if possible:
            self.assertTrue(valid(answer, *args), (args, answer))

    def test_rotation_and_bounds(self):
        for n in range(2, 42, 2):
            for v in range(n):
                seen = set()
                for t in range(n - 1):
                    w = round_partner(n, t, v)
                    self.assertEqual(round_partner(n, t, w), v)
                    seen.add(w)
                self.assertEqual(seen, set(range(n)) - {v})
        for i, t in itertools.product([0, 1, 10**10 - 2, 10**10 - 1],
                                      [0, 1, 10**10 - 2, 10**10 - 1]):
            w = round_partner(10**10, t, i)
            self.assertNotEqual(i, w)
            self.assertEqual(round_partner(10**10, t, w), i)


if __name__ == "__main__":
    unittest.main()
