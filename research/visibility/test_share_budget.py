import unittest
from fractions import Fraction
from itertools import combinations

import share_budget as budget


class ShareBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.groups = budget.scenarios()

    def test_executed_not_planned(self):
        self.assertEqual(list(map(budget.counts, budget.read("admission", "X", 50))),
                         [(127, 47, 52, 99), (120, 43, 38, 81), (120, 43, 44, 87), (133, 58, 51, 109)])

    def test_positive_slopes_required(self):
        x = budget.read("admission", "X", 50)
        with self.assertRaises(ValueError):
            budget.fit(x, x)

    def test_inclusive_and_strict(self):
        models = [((Fraction(20), Fraction(1, 2)),) * 4]
        self.assertEqual(budget.max_rate(models), (32, (36,) * 4, (37,) * 4))
        self.assertEqual(budget.need(models, 1), (28,) * 4)

    def test_integer_enumeration(self):
        # Independent exhaustive search by placing three separators among 32 tokens.
        for name, scenarios in self.groups.items():
            table = [{b: min((b - beta) / slope for beta, slope in column)
                      for b in range(28, 61)} for column in zip(*scenarios)]
            scores = {}
            for a, b, c in combinations(range(35), 3):
                amounts = (28 + a, 27 + b - a, 27 + c - b, 62 - c)
                scores[amounts] = min(t[v] for t, v in zip(table, amounts))
            self.assertEqual(len(scores), 6545)
            rate, allocation, strict = budget.max_rate(scenarios)
            self.assertEqual(max(scores.values()), rate)
            self.assertEqual([v for v in scores if scores[v] == rate], [allocation])
            self.assertEqual(budget.FIXED["F" if name == "pooled" else "W"], allocation)
            self.assertEqual(sum(allocation), 144)
            self.assertGreater(sum(strict), 144)

    def test_witness(self):
        full = self.groups["all-pairs"]
        self.assertEqual(len(full), 16)
        self.assertEqual(budget.max_rate([full[9]])[:2], budget.max_rate(full)[:2])
        self.assertEqual(budget.need(full, 50), (37, 39, 41, 34))
        self.assertEqual(budget.need(full, 80), (47, 51, 54, 43))
        self.assertEqual([sum(budget.need(self.groups["pooled"], q)) for q in (50, 80)], [136, 172])

    def test_relative_order(self):
        full = self.groups["all-pairs"]
        for m in full:
            self.assertGreater(budget.score(m, budget.FIXED["F"]), budget.score(m, budget.FIXED["B"]))
        self.assertEqual([sum(budget.score(m, budget.FIXED[k]) >= 50 for m in full)
                          for k in ("B", "F", "W")], [9, 10, 9])


if __name__ == "__main__":
    unittest.main()
