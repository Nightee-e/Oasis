"""Check gate eligibility, accounting, and the independent timely-arrival control."""
from pathlib import Path
from runpy import run_path
import unittest

j = run_path(str(Path(__file__).with_name("joint_windows.py")))


class JointWindows(unittest.TestCase):
    def test_last_gate(self):
        lag = j["gates"]["lag"]
        # For nominal tick 1, the last usable grant is at (9 + 1 + 62)/9 ms.
        self.assertEqual(lag(1,8_000_000),62)
        self.assertEqual(lag(1,8_000_001),63)
        self.assertEqual(lag(1,0),64)

    def test_missing_or_double_counted(self):
        row = dict(done=800000,lost=0,late=100000,queue_drop=0,worst=500,streak=1,
                   empty=0,stale=0,worst_stale=0,max_gap=205,
                   charged=900000*596,fluid_short=59600000,whole_short=59600000)
        j["account"](row)
        with self.assertRaises(ValueError):
            j["account"](dict(row,queue_drop=1))
        with self.assertRaises(ValueError):
            j["account"](dict(row,whole_short=0))

    def test_summary_and_control(self):
        records = j["summary"]()
        self.assertEqual(len(records),56)
        baseline = j["rows"](j["HERE"]/"margin-pressure.csv")
        baseline = [r for r in baseline if r["cyclic"] and not r["margin"]]
        for label in ("shift","mixed","sync"):
            (control,) = [r for r in records if (r["source"],r["fast"],r["plan"],r["case"])
                          ==("mac","1","2",label)]
            group = [r for r in baseline if
                     ("sync" if r["trial"]>=0 else "shift" if r["stride"] else "mixed")==label]
            for metric,key in zip(("queue_drop","fluid_short","whole_short"),
                                  ("fifo_miss_jobs","fluid_miss_B","fifo_miss_B")):
                self.assertEqual(int(control[metric]),4*sum(r[key] for r in group))


if __name__=="__main__":
    unittest.main()
