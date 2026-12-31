"""Check exact integrals, missing returns, and chronological newest-only selection."""
import unittest
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_age import by_machine, exposure, profile


class Age(unittest.TestCase):
    def test_clock_interval(self):
        # First gap 100. A 50-wide budget leaves from 20 to 40 fresh.
        # Next gap 80. Even its best initial age already exceeds the limit.
        row = exposure([(110, 2, 51, None), (10, 0, 10, 30), (190, 3, 0, 0),
                        (142, 1, 0, 0)], 50)
        self.assertEqual(row, dict(advances=3, span_ns=180,
                                   stale_lo_ns=140, stale_hi_ns=160))
        row = exposure([(1, 0, 0, None), (101, 1, 0, 0)], 50)
        self.assertEqual((row["stale_lo_ns"], row["stale_hi_ns"]), (50, 100))

    def test_same_time_and_no_span(self):
        row = exposure([(1, 1, 0, 0), (1, 0, 100, 120), (21, 2, 0, 0)], 50)
        self.assertEqual(row["stale_hi_ns"], 0)
        for readings in ([], [(6, 2, 1, 3)]):
            self.assertEqual(exposure(readings, 50)["span_ns"], 0)

    def test_periodic_best_case(self):
        row = exposure([(i*100, i, 0, 0) for i in range(40)], 20)
        self.assertEqual(row["stale_lo_ns"]*5, row["span_ns"]*4)
        self.assertEqual(row["stale_lo_ns"], row["stale_hi_ns"])

    def test_time5_sensitivity(self):
        reports = by_machine(HERE, "time5")
        for drift, expected in [(10, [86, 92]), (50, [80, 83])]:
            ten = [row for row in profile(reports, drift*10**6, 50*10**6)
                   if row["phase"] == "10"]
            self.assertEqual([r["min_stale_pct"] for r in ten], expected)
            self.assertEqual([r["seen"] for r in ten], [40, 40])
            self.assertEqual([r["max_stale_pct"] for r in ten], [100, 100])


if __name__ == "__main__":
    unittest.main()
