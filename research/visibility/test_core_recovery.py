from collections import Counter
from fractions import Fraction
from itertools import combinations
import unittest

import core_recovery as c


class RecoveryTest(unittest.TestCase):
    def test_observations(self):
        cases = {}
        for tag, r in c.read("timing"):
            cases.setdefault(tag, Counter()).update(c.audit(r)[0])
        expected = {"O1": (945, 855, 0), "O2": (904, 866, 19), "M1": (894, 837, 0),
                    "M2": (890, 836, 28), "T1": (916, 871, 9), "T2": (921, 871, 12)}
        self.assertEqual({k: (n["timely"], n["covered"], n["empty"])
                          for k, n in cases.items()}, expected)

    def test_recovery(self):
        misses = {}
        gap = Fraction(400*c.MS, 9)
        for tag, r in c.read("pause"):
            stats, first, _, _, holes = c.audit(r)
            if not r["stage_pause_relay"]:
                self.assertFalse(stats["paused"])
                continue
            self.assertEqual(first[1], 40)
            self.assertEqual(stats["paused"], 10)
            (age, _, _), (spacing, _, _), extra = c.playback(r)
            reads = c.reads_in(r)
            self.assertIsNone(c.schedule(reads, age-1, gap))
            self.assertIsNone(c.schedule(reads, 70*c.MS, spacing-1))
            self.assertEqual(age > 70*c.MS, spacing > gap)
            self.assertEqual(bool(extra), bool(holes))
            if holes:
                misses[tag, r["trial"]] = holes, extra
                updated = sorted(reads+[(g, g*c.STEP+c.LIMIT) for g in extra])
                self.assertIsNotNone(c.schedule(updated, 70*c.MS, gap))
        self.assertEqual(misses, {("T1", 4): ({36}, (36,)), ("J1", 3): ({33}, (33,))})

    def test_repair_cost(self):
        for mask in range(64):
            reads = [(0, c.LIMIT), (7, 7*c.STEP+c.LIMIT)]
            optional = []
            for g in range(1, 7):
                if mask & (1 << (g-1)):
                    reads.append((g, g*c.STEP+20*c.MS))
                else:
                    optional.append(g)
            reads.sort()
            dp = c.repairs(reads, optional)
            for size in range(len(optional)+1):
                if any(c.schedule(sorted(reads+[(g, g*c.STEP+c.LIMIT) for g in chosen]),
                                  70*c.MS, Fraction(400*c.MS, 9)) is not None
                       for chosen in combinations(optional, size)):
                    self.assertEqual(len(dp), size)
                    break

    def test_missing_response_not_silent(self):
        r = next(c.read("timing"))[1]
        r["stage_admission_ns"][0] = [None, None]
        with self.assertRaises(ValueError):
            c.audit(r)


if __name__ == "__main__":
    unittest.main()
