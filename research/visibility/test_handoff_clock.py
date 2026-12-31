import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff_clock as h


class Transition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = list(h.blocks())
        cls.lines, cls.missed, cls.pairs, cls.over = h.measure(cls.original)

    def test_warn(self):
        self.assertEqual(self.pairs, 72216)
        self.assertEqual(self.over, [(a,b) for a in range(1,306,4)
                                     for b in range(1197,1250,4)])
        self.assertEqual(self.missed, dict(high=1, low=6, down=6, up=6))

    def test_split(self):
        self.assertEqual(h.best(self.lines), (3362,4510,76279680))
        for x in (0,3361,3362,3500,4510,4511,5000):
            expected = h.envelope(self.lines, x)
            plan = list(h.split(self.original, x))
            _, _, _, gaps = h.verify(plan)
            actual, missed, _, over = h.measure(plan)
            self.assertEqual(h.envelope(actual, 0), expected)
            self.assertEqual(gaps, [expected["high"], expected["low"]])
            self.assertEqual(missed, self.missed)
            self.assertEqual(3362 <= x <= 4510, max(expected.values()) == 76279680*9
                             and expected["high"] <= 24637632*9)
            if x == 3500:
                self.assertFalse(over)
        with self.assertRaises(ValueError):
            list(h.split(self.original, 5001))

    def test_low_to_low(self):
        # 34 is not preserved by arbitrary same-tier permutations.
        seen = [set() for _ in range(h.G)]
        for _, kind, c, _, _, at, _ in self.original:
            if kind == "pose":
                seen[c].add(at//(100*h.TICK))
        self.assertEqual(sum(t >= 34 for t in seen[306]) +
                         sum(t < 34 for t in seen[362]), 33)

    def test_wide(self):
        plan = list(h.blocks(32, size=598))
        self.assertEqual(h.best(h.measure(plan)[0]), (3374,4505,76282976))
        result = list(h.split(plan, 3500))
        h.verify(result, 32, charge=598)
        self.assertFalse(h.measure(result)[3])


if __name__ == "__main__":
    unittest.main()
