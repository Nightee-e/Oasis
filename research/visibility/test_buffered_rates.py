"""Direct checks of release feasibility, path costs and intact historical traces."""
import itertools
from pathlib import Path
import runpy
import unittest

root = Path(__file__).resolve().parent
api = runpy.run_path(str(root / "buffered_rates.py"))
Plan, P = api["Plan"], api["P"]


class BufferedTests(unittest.TestCase):
    def test_period_and_roles(self):
        for rate, expected in ((45, [0, 1, 3, 5, 7, 8, 10, 12, 14]), (50, [0, 1, 3, 4, 6])):
            p = Plan(rate)
            period = range(p.length)
            a = {i for i in period if 0 in p.routes(i, 0)}
            b = {i for i in period if 1 in p.routes(i, 0)}
            self.assertEqual(a, set(expected))
            self.assertEqual(b, {i+1 for i in expected})
            self.assertEqual(a | b, set(period))
            self.assertEqual(len(a & b), 2)
            self.assertEqual(rate*p.length, 40*(len(a)+len(b)))
            for i in range(-8, 80):
                self.assertEqual(p.routes(i, 0), tuple(j^1 for j in p.routes(i+p.length, 1)))

    def test_stable_lane_and_every_extra_subset(self):
        # Move the first and last included generations through each period boundary.
        for rate in api["PLANS"]:
            p = Plan(rate)
            for lane in (0, 1):
                for start in range(p.length):
                    window = range(start, start+p.length)
                    must = {g for g in window if lane in p.routes(g, 0)}
                    optional = sorted(set(window) - must)
                    for bits in itertools.product((False, True), repeat=len(optional)):
                        ids = sorted(must | set(itertools.compress(optional, bits)))
                        times, breaks = p.schedule(ids)
                        self.assertEqual(breaks, [])
                        for g, t in zip(ids, times):
                            self.assertTrue(0 <= t-p.deadline(g) <= p.buffer)
                        for a, b in zip(times, times[1:]):
                            self.assertTrue(0 < b-a <= p.gap)

    def test_interval_bound_against_all_histories(self):
        for rate in api["PLANS"]:
            p = Plan(rate)
            for bits in itertools.product((False, True), repeat=12):
                ids = list(itertools.compress(range(12), bits))
                # No state update or recurrence in this independent interval test.
                bad = next((g for k, g in enumerate(ids)
                            if any((g-h)*P*p.scale > (k-j)*p.gap+p.buffer
                                   for j, h in enumerate(ids[:k]))), None)
                times, breaks = p.schedule(ids)
                self.assertEqual(breaks[0] if breaks else None, bad)
                if bad is None:
                    self.assertTrue(all(t <= p.deadline(g)+p.buffer for t, g in zip(times, ids)))

    def test_switching_fault_even_without_adjacent_losses(self):
        for rate, end in ((45, 12), (50, 8)):
            p = Plan(rate)
            ids = [0, 1] + list(range(2, end+1, 2))
            self.assertTrue(all(len(p.routes(i, 0)) == 1 for i in range(3, end, 2)))
            self.assertEqual(p.schedule(ids)[1], [end])
            self.assertEqual(p.schedule(ids[:-1])[1], [])

    def test_start_and_rollback(self):
        for rate in api["PLANS"]:
            p = Plan(rate)
            self.assertEqual(p.schedule([]), ([], []))
            self.assertEqual(p.schedule([1]), ([p.deadline(1)+p.buffer], []))
            for invalid in ([1, 1], [2, 0], [-1], [False]):
                self.assertRaises(ValueError, p.schedule, invalid)

    def test_whole_nanosecond_margin(self):
        p = Plan(50)
        t = p.gap//p.scale
        self.assertEqual(t, 40_000_000)
        phase_range = api["phase"]["phase_range"]
        self.assertEqual(phase_range([0, t+4_444_444], 90)["over_width"], 0)
        self.assertGreater(phase_range([0, t+4_444_445], 90)["over_width"], 0)
        p = Plan(45)
        self.assertNotEqual(p.gap % p.scale, 0)

    def test_masked_old_traces(self):
        for device, folder in (("mac", root), ("windows", root.parents[1]/"analysis")):
            for name in ("twin", "release"):
                rows = list(api["replay"](folder/f"{name}-{device}.jsonl"))
                self.assertEqual(len(rows), 20)
                for row in rows:
                    self.assertEqual(row["planned"], 2*row["rate"])
                    self.assertEqual(row["missing_head"]+row["missing_tail"], 0)
                    self.assertEqual(bool(row["breaks"]), row["case"] == "common")
                    self.assertEqual(bool(row["stable"]), row["case"] != "common")
                    if row["case"].startswith("stop_"):
                        self.assertEqual(row["accepted"], 73 if row["rate"] == 45 else 74)
                        self.assertEqual(row["rounded_over_width"], 80 if row["rate"] == 45 else 0)


if __name__ == "__main__":
    unittest.main()
