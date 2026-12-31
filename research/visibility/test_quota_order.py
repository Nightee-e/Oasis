"""Direct cuts on actual cyclic graphs. No sorting theorem in the oracle."""
from collections import Counter
from itertools import combinations_with_replacement, permutations, product
from pathlib import Path
from runpy import run_path
import csv
import unittest

HERE = Path(__file__).resolve().parent
m = run_path(str(HERE / "quota_order.py"))


def degrees(h, g, mask):
    return [sum(mask[(v - j) % h] for j in range(g)) for v in range(h)]


def explicit(left, right, g):
    # Enumerate every cut of a fixed graph (right side optimized one vertex at a time).
    result = []
    for bits in product(range(2), repeat=len(left)):
        t = degrees(len(left), g, bits)
        cost = sum(a for a, x in zip(left, bits) if not x)
        cost += sum(min(b, y) for b, y in zip(right, t))
        result.append((cost, sum(bits), sum(b > y for b, y in zip(right, t))))
    return min(result)


class Order(unittest.TestCase):
    def test_every_left_subset(self):
        for h in range(1, 10):
            for g in range(h + 1):
                for bits in product(range(2), repeat=h):
                    x = sum(bits)
                    y = sorted(degrees(h, g, bits))
                    ref = sorted(degrees(h, g, [1] * x + [0] * (h - x)))
                    for t in range(1, g + 1):
                        self.assertEqual(m["reach"](h, g, x, t), sum(v >= t for v in ref))
                    for k in range(h + 1):
                        self.assertGreaterEqual(sum(y[:k]), sum(ref[:k]))

    def test_every_histogram_and_permutation(self):
        for h in range(1, 4):
            for g in range(h + 1):
                options = list(combinations_with_replacement(range(g + 1), h))
                for a, b in product(options, repeat=2):
                    direct = min(explicit(u, v, g) for u in set(permutations(a))
                                 for v in set(permutations(b)))
                    self.assertEqual(m["worst"](h, g, Counter(a), Counter(b)), direct)

    def test_half_and_large(self):
        for g in range(2, 28, 2):
            for q in range(g // 2 + 1):
                h = 2 * g
                self.assertEqual(m["half_case"](h, g, q)[0], q * (g - q))
                # The two windows select only high-to-high edges; neither endpoint overfills.
                deg_l, deg_r = Counter(), Counter()
                for left in range(h // 2):
                    for offset in list(range(q)) + list(range(g - q, g)):
                        right = (left + offset) % h
                        if right < g // 2 or right >= (h + g) // 2:
                            deg_l[left] += 1
                            deg_r[right] += 1
                self.assertEqual(sum(deg_l.values()), q * (g - q))
                self.assertLessEqual(max([0, *deg_l.values(), *deg_r.values()]), q)
        with (HERE / "quota-order.csv").open() as f:
            self.assertEqual(list(csv.reader(f))[1:], [list(map(str, row)) for row in m["examples"]()])
        self.assertEqual(m["half_case"](500000, 1250, 306)[0], 288864)

    def test_cap_above_degree_and_empty(self):
        self.assertEqual(m["worst"](0, 0, {}, {}), (0, 0, 0))
        self.assertEqual(m["worst"](5, 2, {9: 5}, {7: 5})[0], 10)
        for args in [(1, 2, {1: 1}, {1: 1}), (2, 1, {1: 1}, {1: 2}),
                     (1, 1, {0: 1}, {-1: 1})]:
            with self.assertRaises(ValueError):
                m["worst"](*args)


if __name__ == "__main__":
    unittest.main()
