from collections import Counter
from itertools import product
import unittest

import pair_audit as pair


class PairAuditTests(unittest.TestCase):
    def test_exact_minimum(self):
        # Independent brute force on every small arrangement, including impossible plans.
        for states in product((None, pair.OK, pair.BUSY), repeat=6):
            bad = [i for i, s in enumerate(states) if s == pair.BUSY]
            costs = []
            for fill in product((False, True), repeat=len(bad)):
                hit = [s == pair.OK for s in states]
                for k, value in zip(bad, fill):
                    hit[k] = value
                if all(a or b for a, b in zip(hit, hit[1:])):
                    costs.append(sum(fill))
            if costs:
                self.assertEqual(pair.minimum_repairs(states), min(costs))
            else:
                with self.assertRaises(ValueError):
                    pair.minimum_repairs(states)

    def test_raw_trials(self):
        rows = pair.read()
        for case, expected in (("BX", (588, 117, 141, 21, 120, 90, 20, 7, 614, 586)),
                               ("FX", (622, 69, 75, 3, 72, 63, 2, 4, 635, 627))):
            t = Counter()
            for row in rows:
                if row["case"] == case:
                    t.update(pair.inspect(row))
            self.assertEqual(tuple(t[k] for k in ("on_time", "repair", "missing_lanes",
                             "both_missing", "uncovered", pair.BUSY, pair.FIRST, pair.LAST,
                             (25, "timely"), (25, "covered"))), expected)
            self.assertEqual(t[0, "covered"] + t["uncovered"], 636)
            for a, b in zip(pair.CUTS, pair.CUTS[1:]):
                for key in ("free", "covered", "timely"):
                    self.assertLessEqual(t[a, key], t[b, key])

    def test_busy_must_have_prior_reply_outstanding(self):
        row = pair.read()[0]
        next(o for o in row["stage_omissions_ns"] if o[2] == 0)[3] = 9_000_000_000
        with self.assertRaises(ValueError):
            pair.inspect(row)

    def test_deadline_is_inclusive(self):
        row = pair.read()[0]
        p = next(p for group in row["stage_path_ns"] for p in group
                 if p is not None and p[3] is not None and p[3] < pair.LIMIT)
        p[3] = pair.LIMIT
        timely = pair.inspect(row)[pair.OK]
        p[3] += 1
        self.assertEqual(pair.inspect(row)[pair.OK], timely-1)


if __name__ == "__main__":
    unittest.main()
