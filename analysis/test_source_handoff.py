"""Independent replay of the source test decisions and published counters."""
import csv
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import source_handoff as sh
import split_budget as sb


class Source(unittest.TestCase):
    def test_results(self):
        rows = [json.loads(line) for line in (HERE/"source-handoff-windows.jsonl").read_text().splitlines()]
        cases = []
        for via in (False,True):
            cases.extend((via,f,[80]*4) for f in ("None","Edge","Revoke","Down"))
            cases.extend((via,"None",kib) for kib in ([56]*4,[40,80,80,80],[80,56,80,80]))
        self.assertEqual([(r["via"],r["fault"],r["kib"]) for r in rows], cases+cases[::-1])
        for r in rows:
            self.assertEqual(len(r["wire"]),4)
            self.assertEqual(len(r["pose_late"]),8)
            self.assertEqual(len(r["stage"]),2)
            for flow in r["stage"]:
                hops = flow["hops"]
                self.assertEqual(sum(hops.get(k,0) for k in ("closed","queued","denied","unfed")),496)
                self.assertEqual(hops["unseen"],0)
                self.assertEqual(hops["unacked"],0)
                if r["kib"] == [80]*4:
                    gap = r["via"] and r["fault"] in ("Down","Revoke")
                    self.assertEqual(flow["missing"],[0,0,8 if gap else 0,0])
                    self.assertEqual(sum(flow["late"]),0)
                    self.assertEqual(sum(map(sum,r["pose_late"])),0)

    def test_split_room(self):
        with (HERE/"handoff-split-budget-windows.csv").open(encoding="ascii") as f:
            rows = list(csv.DictReader(f))
        split,_ = sb.load()
        bounds = list(sb.compare(split))
        self.assertEqual(len(rows),8)
        for r,b in zip(rows,bounds,strict=True):
            x = int(r["exact_B"])
            self.assertEqual(int(r["jitter_ms"]), b["jitter_ms"])
            self.assertLessEqual(b["guaranteed_B"],x)
            self.assertLessEqual(x,b["ceiling_B"])
            self.assertLess(x,160)

    def test_fanout(self):
        for via in (False,True):
            for g in range(160):
                plan = sh.plan(via,g)
                degree = [sum(h in sh.LINKS[e] for e,_ in plan) for h in (sh.S,sh.A,sh.B,sh.C)]
                if g<80:
                    expected = [1,3,0,2]
                elif g<96:
                    expected = [1,3,2,2] if via else [2,2,2,2]
                else:
                    expected = [1,0,3,2]
                self.assertEqual(degree,expected)

    def test_grant_boundary(self):
        t = 88*sh.TICK
        self.assertEqual(sh.policy("Revoke",2,sh.A,t-1),"queued")
        self.assertEqual(sh.policy("Revoke",2,sh.A,t),"denied")
        self.assertEqual(sh.policy("Revoke",2,sh.B,t),"queued")
        self.assertEqual(sh.policy("Down",2,sh.B,t),"closed")
        self.assertEqual(sh.policy("Edge",2,sh.B,t),"queued")

    def test_no_synthetic_forward(self):
        empty = dict(received=[],acks=[])
        r = dict(via=True,fault="None",ends=[empty]*10,generated=[[0,0]],
                 attempts=[[0,0,0,0,"queued"],[3,0,0,1,"queued"]])
        with self.assertRaisesRegex(ValueError,"without source"):
            sh.directions(r,0)
        r["ends"][1]=dict(received=[(0,2)],acks=[])
        r["attempts"].append([3,0,1,1,"queued"])
        with self.assertRaisesRegex(ValueError,"before upstream"):
            sh.directions(r,0)


if __name__=="__main__":
    unittest.main()
