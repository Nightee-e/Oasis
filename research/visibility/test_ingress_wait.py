from itertools import combinations
from pathlib import Path
from runpy import run_path
import unittest

m = run_path(str(Path(__file__).with_name("ingress_wait.py")))


class Blocked(unittest.TestCase):
    def test_exclude_the_unfinished_job_include_ties(self):
        times = [1, 1, 2, 1000000, 1000001]
        self.assertEqual(m["successors"](times, 0, 1000000), (3, 1, 2000000))
        self.assertEqual(m["successors"](times, 3, 1000000), (0, 0, 0))
        with self.assertRaises(ValueError):
            m["successors"](times, 4, 1000000)

    def test_unknown_positions(self):
        rows = [(4, 0, 20), (3, 1, 2000000), (0, 0, 0), (2, 2, 4000000)]
        for k in range(1, len(rows) + 1):
            options = []
            for xs in combinations(rows, k):
                size, over, waits = zip(*xs)
                options.append((min(size), max(size), sum(size), sum(over), sum(waits)))
            self.assertEqual(m["bounds"](rows, k), tuple(map(min, zip(*options))))
        self.assertEqual(m["bounds"](rows, 0), (0,) * 5)
        with self.assertRaises(ValueError):
            m["bounds"](rows, 5)


if __name__ == "__main__":
    unittest.main()
