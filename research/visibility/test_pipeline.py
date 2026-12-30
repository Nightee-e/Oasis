from contextlib import redirect_stdout
from fractions import Fraction as F
from io import StringIO
from itertools import product
import random
import unittest

import audit_pipeline as audit
import pipeline as model
import pipeline_udp as udp


class PipelineTests(unittest.TestCase):
    def test_exact_window_envelope(self):
        rng = random.Random(639)
        for rate, (length, count) in model.CADENCES.items():
            for _ in range(50):
                stages = []
                for _ in range(rng.randrange(1, 11)):
                    pairs = []
                    for _ in range(rng.randrange(1, 4)):
                        p = rng.randrange(1, 5)
                        pairs.append((p, rng.randrange(25*length*p//count+1)))
                    stages.append((rng.randrange(1, 26), pairs))
                expected = sum(h for h, _ in stages) + model.queue_delay(
                    rate, [v for _, constraints in stages for v in constraints])
                self.assertEqual(max(model.fifo(rate, stages, n=80)), expected)

    def test_queue_limits_and_mixed_strides(self):
        self.assertIsNone(model.queue_delay(50, [(1, 41)]))
        self.assertEqual(model.queue_delay(50, [(1, 38)]), 14)
        self.assertEqual(model.queue_delay(50, [(2, 79)]), 16)
        self.assertEqual(model.queue_delay(50, [(1, 38), (2, 79)]), 17)
        for window in (1, 2):
            ages = model.fifo(50, [(25, [(window, 40)])]*10)
            self.assertEqual(max(ages), 270 if window == 1 else 250)
        self.assertGreater(max(model.fifo(80, [(25, [(1, 40)])]*10)), 250)
        with self.assertRaises(ValueError):
            model.queue_delay(50, [(0, 40)])

    def test_periodic_layout(self):
        self.assertEqual(len(udp.NODES), 189)
        self.assertEqual(len(udp.cases()), 36)
        for first in (0, 1):
            slots = [(25*g+wait, lane, g) for g in range(-8, 160)
                     for lane, wait in model.dispatch("paced", g, first)]
            self.assertEqual(slots, [(j*20, (j % 2)^first, 4*j//5) for j in range(-10, 200)])
            self.assertEqual(max(at-25*g for at, _, g in slots), 20)
        for lane in (0, 1):
            self.assertEqual(len(udp.PATH[lane]), 11)
            self.assertEqual(sum(len(udp.CHILDREN[lane, d]) for d in range(10)), 99)
            for d in range(10):
                self.assertIn(udp.PATH[lane][d+1], udp.CHILDREN[lane, d])

    def test_causal_playout_at_tight_boundaries(self):
        # For each four-generation block, cover one preceding and one following
        # block boundary. Test good lanes at the last legal delivery, and each
        # unreliable slot absent, on its slot or as late as the common deadline.
        cases = 0
        for good in (0, 1):
            for a in (0, 4):
                group = list(range(a-3, a+6))
                plan = [(g, t, off) for g in group for t, off in model.dispatch("paced", g)]
                for choices in product((None, "slot", "late"), repeat=sum(t != good for _, t, _ in plan)):
                    arrivals = {}
                    choices = iter(choices)
                    for g, t, off in plan:
                        state = "slot" if t == good else next(choices)
                        if state:
                            val = 230+off if state == "slot" else 250
                            arrivals[g] = min(arrivals.get(g, 251), val)
                    for margin in (0, 3):
                        writes = []
                        for g in group:
                            first = arrivals.get(g)
                            if first is not None and first < 250:
                                first -= margin
                            elif g in arrivals and any(q == g and t == good for q, t, _ in plan):
                                first = min(250-margin, first)
                            due = model.playout(g, first, g-1 in arrivals, reserve=margin)
                            if due is not None:
                                self.assertTrue(first <= due <= 250)
                                writes.append(g*25+due)
                        self.assertEqual(len(writes), len(arrivals))
                        self.assertTrue(all(0 < y-x <= 40 for x, y in zip(writes, writes[1:])))
                        cases += 1
        self.assertGreater(cases, 1000)
        self.assertIsNone(model.playout(4, 251, False))

    def test_early_duplicate_can_break_the_gap(self):
        # B is good. Slots -1,0,1,3 deliver generations -1,0,0,2.
        first_read_only = [-20, 0, 60]
        self.assertEqual(max(y-x for x, y in zip(first_read_only, first_read_only[1:])), 60)
        self.assertEqual(model.playout(0, 230, True), 250)
        self.assertEqual(model.playout(0, 230, False), 230)

    def test_joint_grid(self):
        with redirect_stdout(StringIO()):
            model.verify_joint()

    def test_real_trials(self):
        with redirect_stdout(StringIO()):
            trials = audit.report()
            slots = audit.extra_report("window")
            play = audit.extra_report("play")
            reserve = audit.extra_report("guard")
        self.assertEqual(sum(len(rows) for rows in trials.values()), 36)
        self.assertEqual([slots[k]["timely"] for k in (1, 2)], [273, 480])
        self.assertEqual((play[0]["writes"], play[0]["over40"]), (912, 152))
        self.assertEqual([reserve[k]["over250"] for k in (0, 3)], [212, 0])
        self.assertEqual([reserve[k]["over4frames"] for k in (0, 3)], [0, 0])

    def test_bad_summary(self):
        import json
        row = json.loads(audit.DATA.read_text().splitlines()[0])
        row["arrivals"][0][0] = -1
        with self.assertRaises(ValueError):
            audit.audit(row)

    def test_cross_region(self):
        self.assertEqual(sum(model.BUDGET), 230)
        with redirect_stdout(StringIO()):
            results = model.regional_report()
        for counts, uniform, optimized in results:
            self.assertEqual(counts, [5000949999]*2)
            self.assertEqual(uniform, F(5000, 18))
            self.assertEqual(optimized, F(10010, 40))
        work = model.jobs(model.link_profile(1))
        self.assertLess(model.replay_fifo(work, F(250), 100), 0)
        self.assertGreaterEqual(model.replay_fifo(work, F(10010, 40), 100), 0)


if __name__ == "__main__":
    unittest.main()
