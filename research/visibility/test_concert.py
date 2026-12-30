import unittest

from concert import (DEMANDS, LINKS, coverage, cuts, first_full, integral_capacity,
                     paths, peers, sensitivity, split_witness)


class ConcertTests(unittest.TestCase):
    def test_rotations_include_small_odd_groups(self):
        for n in range(2, 42):
            for h in (0, 1, 2):
                seen = [set() for _ in range(n)]
                for t in range(n + 2):
                    active = [peers(n, h, t, v) for v in range(n)]
                    for v, adjacent in enumerate(active):
                        self.assertLessEqual(len(adjacent), h)
                        self.assertNotIn(v, adjacent)
                        for w in adjacent:
                            self.assertIn(v, active[w])
                        seen[v].update(adjacent)
                    self.assertEqual(min(map(len, seen)), coverage(n - 1, h, t + 1))

    def test_sensitivity(self):
        rows = list(sensitivity())
        self.assertEqual(len(rows), 70)
        for k, h, spare, q, minute, ten, full in rows:
            self.assertEqual(h + spare, k)
            self.assertTrue(0 <= minute <= ten <= q)
            if not h:
                self.assertIsNone(full)
                self.assertEqual(ten, 0)
                continue
            self.assertEqual(full, first_full(q, h) * 10)
            self.assertLess(coverage(q, h, full // 10 - 1), q)
            self.assertEqual(coverage(q, h, full // 10), q)
        self.assertIn((8, 1, 7, 100, 5, 59, 1010), rows)
        self.assertIn((2, 2, 0, 10**10 - 1, 12, 120, 50_000_000_000), rows)

    def test_cuts_are_not_sufficient(self):
        self.assertEqual(len(list(cuts())), 15)
        self.assertTrue(all(required <= capacity for _, required, capacity in cuts()))
        self.assertEqual(sum(min(map(len, paths(*pair))) for pair in DEMANDS), 8)
        self.assertEqual(len(LINKS), 6)
        self.assertEqual(split_witness(), dict.fromkeys(LINKS, 1))
        self.assertEqual(integral_capacity(), 2)


if __name__ == "__main__":
    unittest.main()
