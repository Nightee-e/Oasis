"""Boundary and mutation tests for the first shared-egress batch."""
import copy
import json
from pathlib import Path
import runpy
import unittest

api = runpy.run_path(str(Path(__file__).with_name("stage_audit.py")))
rows = list(map(json.loads, api["DEFAULT"].read_text(encoding="utf-8").splitlines()))
L = api["LIMIT"]


class TestAudit(unittest.TestCase):
    def test_read_at_cutoff_and_reply_after(self):
        self.assertEqual(api["classify"]([1,2,3,L,2*L,3*L]), "ok")
        self.assertEqual(api["classify"]([1,2,3,L+1,2*L,3*L]), "late_viewer")
        self.assertEqual(api["classify"]([1,L,L+1,L+1,2*L,3*L]), "late_forward")
        self.assertEqual(api["classify"]([1,None,None,None,-3,None]), "missing_relay")

    def test_corrupted_path(self):
        for p in ([1,2,1,4,2,4],[1,2,None,4,2,4],[1,None,None,None,3,None],
                  [6,None,None,None,-5,None],[-1,1,1,2,1,2]):
            self.assertRaises(ValueError, api["classify"], p)

    def test_only_designated_paths(self):
        bad = copy.deepcopy(rows[1])
        bad["stage_path_ns"][0].reverse()
        self.assertRaises(ValueError, api["paths"], bad)

    def test_all_windows_and_false_duplicate(self):
        for r in rows:
            stats, bins = api["paths"](r)
            self.assertEqual(sum(bins[3])+stats["duplicate"],stats["ok"])
            self.assertEqual(sum(bins[3][-3:]),0)
            self.assertEqual(stats["forwarded"]-stats["expired_forward"],stats["paths_2"])

    def test_egress_all_intervals(self):
        for r in rows:
            self.assertEqual(len(api["meter"](r)),4)
        r = copy.deepcopy(rows[0])
        r["stage_meter"][-1][0][1] += 100000
        self.assertRaises(ValueError,api["meter"],r)

    def test_extra_rate_applies_only_to_the_assigned_sender(self):
        rates = [61440, 28672, 28672, 28672]
        grid = [[[i*10**9, i*rate, i*10**9, 0, 0] for rate in rates] for i in range(10)]
        r = {"stage_meter": grid}
        self.assertEqual(len(api["meter"](r, rates)), 4)
        self.assertRaises(ValueError, api["meter"], r, rates[::-1])
        self.assertRaises(ValueError, api["meter"], r, rates[:1])
        grid[1][0][1] += 4097
        self.assertRaises(ValueError, api["meter"], r, rates)

    def test_joint_with_scheduled_absences(self):
        r = copy.deepcopy(rows[0])
        clean = (1<<100)-1
        r["masks"] = [[hex(clean),hex(clean)] for _ in range(12)]
        r["masks"][2][0] = hex(clean ^ (1<<99))
        r["masks"][3][0] = hex(clean ^ sum(1<<i for i in range(9,100,10)))
        r["stage_fresh_us"] = [[3_800_000,0] for _ in range(100)]
        r["observations_frames_fresh_us_p95_us"] = [[1,4_750_000,1] for _ in range(100)]
        self.assertEqual(api["members"](r)["joint"],set(range(100)))
        r["masks"][2][1] = hex(clean^(1<<99))
        r["observations_frames_fresh_us_p95_us"][59][1] -= 1
        self.assertEqual(api["members"](r)["joint"],set(range(100))-{59,99})


if __name__ == "__main__":
    unittest.main()
