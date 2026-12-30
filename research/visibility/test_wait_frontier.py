from collections import Counter
from fractions import Fraction as F
from itertools import combinations
import unittest

import wait_frontier as model


class WaitTests(unittest.TestCase):
    def test_exact_bound(self):
        for i in range(161):
            r = F(i, 4)
            self.assertEqual(model.scripted(r), model.delay_bound(r))
        with self.assertRaises(ValueError):
            model.delay_bound(F(401, 10))
        self.assertGreater(model.scripted(41, 10), model.scripted(41, 2))

    def test_periodic_schedules(self):
        # Exhaust all periodic lanes with 5 planned copies out of 8.
        for service in (25, 30, 35, F(75, 2), 38, 39, 40):
            def worst(phase):
                points = [25*(g + 8*turn) for turn in range(3) for g in phase]
                return max((i-j)*service - (points[i]-points[j])
                           for i in range(len(points)) for j in range(i+1))
            self.assertEqual(min(worst(p) for p in combinations(range(8), 5)),
                             model.delay_bound(service))

    def test_observations(self):
        p, w, change = (sum(items, Counter()) for items in list(zip(*model.pairs()))[1:])
        metrics = ("copies", "generations", "covered", "empty", "ack_over40")
        self.assertEqual(tuple(p[k] for k in metrics), (720, 621, 551, 1, 7))
        self.assertEqual(tuple(w[k] for k in metrics), (765, 614, 597, 11, 26))
        self.assertEqual((w["waits"], w["resumed"], w["resumed_timely"]), (93, 86, 71))
        self.assertEqual((w["without_generations"], w["without_covered"]), (596, 524))
        self.assertEqual((change["copies_gained"], change["copies_lost"]), (78, 33))
        self.assertEqual((change["generations_gained"], change["generations_lost"]), (18, 25))
        self.assertEqual((change["loss_unsent"], change["loss_waited"],
                          change["loss_late_no_wait"], change["lost_generation_no_wait"]), (6, 20, 13, 9))

    def test_independent_coverage(self):
        self.assertEqual(model.keysets(set())["empty"], set(range(159)))
        result = model.keysets({(0, 0), (1, 1), (159, 0), (159, 1)})
        self.assertEqual(result["covered"], {0, 158})
        self.assertEqual(result["empty"], set(range(2, 158)))


if __name__ == "__main__":
    unittest.main()
