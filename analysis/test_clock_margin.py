import unittest
from itertools import product

import clock_margin as m


class Clock(unittest.TestCase):
    def test_exact_ends(self):
        starts = [3, 6, 10, 13]
        self.assertEqual(m.window(starts, 3, 13, 3), (0, 3))
        self.assertEqual(m.window(starts, 4, 12, 3), (1, 2))
        self.assertEqual(m.window(starts, 7, 8, 3), (2, 2))
        self.assertEqual(m.window(starts, 7, 20, 3), (2, 4))

    def test_periodic_small_instances(self):
        # Four slots, one job per supplied interval. Half-open and circular.
        choices = [(0,0),(0,1),(1,3),(2,4),(3,5),(4,5),(3,6)]
        for windows in product(choices, repeat=3):
            states = {0}
            for a,b in windows:
                states |= {u | 1 << (j%4) for u in states for j in range(a,b)}
            expected = max(v.bit_count() for v in states)
            plan = m.assign(windows, 4)
            self.assertEqual(m.certify(windows, plan)[0], expected, windows)

    def test_certificate_rejects_bad_allocations(self):
        for plan in ([0,0],[-1,1],[1,0]):
            with self.assertRaises(ValueError):
                m.certify([(0,1),(0,2)],plan)


if __name__ == "__main__":
    unittest.main()
