"""Check the cumulative-service implementation against the independent Mac queues."""
from pathlib import Path
from runpy import run_path
import unittest

m = run_path(str(Path(__file__).with_name("margin_pressure.py")))


class Replay(unittest.TestCase):
    def test_due_before_service_and_no_early_send(self):
        # A late charge cannot use the previous unused room. Then its deadline expires.
        prefix = [0,5,9]
        slots = [(0,0,30),(1,0,4),(2,1,4),(2,2,0)]
        self.assertEqual(m["step"](slots,prefix,0,0),(1,1,5,2,9))

    def test_split_restarts_and_carry(self):
        self.assertEqual(m["step"]([(1,0,2),(1,0,3),(1,1,0)],[0,5],0,0),
                         (0,1,5,1,5))
        # One older 3 B job can finish before the new release. No free tail at the seam.
        self.assertEqual(m["step"]([(1,0,3),(2,1,0)],[0,3,6],0,0),(0,0,0,1,3))

    def test_original_calendar(self):
        w = m["wire"]
        sides = m["traces"]()
        for side in (0,1):
            for stride in (0,17,37,67):
                data = [pair[side] for pair in sides]
                expected = w["scenario"](data,90,2,"mixed" if not stride else "shift",-1,stride)
                charges = m["costs"](data,-1,stride)
                self.assertEqual(sum(charges),expected[4])
                self.assertEqual(m["run"](charges,0,False)[:3],expected[-3:])

    def test_stored_periods_and_all_legacy_offsets(self):
        read = m["wire"]["p"]["f"]["rows"]
        records = read(m["HERE"]/"margin-pressure.csv")
        by_key = {(r["trial"],r["stride"],r["side"],r["margin"],r["cyclic"]):r for r in records}
        self.assertEqual(len(records),424)
        self.assertEqual(len(by_key),424)
        for (trial,stride,side,extra,cyclic),r in by_key.items():
            source = by_key[trial,stride,side,0,0]
            self.assertEqual((r["carry_jobs"],r["carry_bytes"]),(0,0))
            self.assertEqual(r["jobs"],180000*(5 if cyclic else 1))
            self.assertEqual(r["total_B"],source["total_B"]*(5 if cyclic else 1))
            self.assertLessEqual(r["fluid_miss_B"],r["fifo_miss_B"])
            if extra and stride:
                self.assertEqual(r["fifo_miss_jobs"],0)
        for row in read(m["margin"]["MAC"]/"wire-shift.csv"):
            original = by_key[-1,row["stride"],row["side"],0,0]
            for k in ("jobs","fluid_miss_B","fifo_miss_jobs","fifo_miss_B"):
                self.assertEqual(original[k],row[k])


if __name__=="__main__":
    unittest.main()
