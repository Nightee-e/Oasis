"""Offline reproducibility and small independent optimality oracles."""
import csv
from itertools import product
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
from age import bound, inverse, minimum, peaks, tables
from cadence import fixture, latest, one, prepare, N, G
from evidence import clocks, shaped, summary, sumrange, validate

HERE=Path(__file__).resolve().parent


def saved(name):
    with (HERE/name).open(encoding="utf-8") as f:
        return list(csv.reader(f))


class TestCadence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plans,cls.cap,cls.actions=prepare()

    def test_small_cycles(self):
        for size in (1,2,3,4):
            for cap in product(range(4),repeat=size):
                for step in (0,1,2,3):
                    feasible=[y for y in product(*(range(x+1) for x in cap))
                              if all(abs(y[j]-y[j-1])<=step for j in range(size))]
                    self.assertEqual(latest(cap,step),list(map(max,zip(*feasible))))
        for cap,step in (([],0),([-1],1),([2],-1)):
            with self.assertRaises(ValueError):
                latest(cap,step)

    def test_every_group_and_circular_neighbor(self):
        shifts,stats=one(self.cap,self.actions,4_500_000)
        self.assertEqual(stats,(6_039_320,0,0))
        self.assertEqual(len(self.actions),66400)
        for ceiling,row in zip(self.cap,shifts):
            for i,x in enumerate(row):
                self.assertEqual(x,min(c+4_500_000*min(abs(i-j),N-abs(i-j)) for j,c in enumerate(ceiling)))
        self.assertEqual(saved("captures.csv"),[list(map(str,r)) for r in fixture(self.plans,shifts)])
        self.assertEqual(saved("slots.csv"),[r[:-1] for r in saved("captures.csv")])

    def test_independent_reverse_bound(self):
        limits,_=inverse(self.cap,self.actions)
        for row in saved("cadence.csv")[1:]:
            rate,count,tail,*bins=map(int,row)
            self.assertEqual(count,len(self.actions))
            self.assertEqual(tail,bound(limits,rate))
            _,stats=one(self.cap,self.actions,rate)
            self.assertEqual(list(stats),[tail,*bins])
        self.assertEqual(minimum(limits,6_000_000),4_460_680)
        self.assertIsNone(minimum(limits,6_995_232))
        for target,step,*_ in tables(self.plans,self.cap,self.actions):
            if step=="infeasible":
                continue
            self.assertGreaterEqual(one(self.cap,self.actions,step)[1][0],target)
            if step:
                self.assertLess(one(self.cap,self.actions,step-1)[1][0],target)

    def test_age_and_nesting(self):
        rows=[]
        prev=None
        for tag,shift in (("original",[[0]*N for _ in range(G)]),
                          ("fixed",one(self.cap,self.actions,0)[0]),
                          ("adjusted",one(self.cap,self.actions,4_500_000)[0])):
            values=list(peaks(self.plans,shift))
            if prev is not None:
                self.assertTrue(all(x[-1]<=y[-1] for x,y in zip(values,prev)))
            rows.extend([[tag,*map(str,r)] for r in values])
            prev=values
        self.assertEqual(rows,saved("peak-age.csv")[1:])


class TestData(unittest.TestCase):
    def test_no_missing_round(self):
        tab=clocks()
        self.assertEqual(len(tab),120)
        self.assertEqual([[str(x) for x in row] for row in summary(tab)],saved("clock-summary.csv"))
        adj=[r for (n,_,_,p),r in tab.items() if n>=12 and p==100]
        self.assertEqual(sumrange(adj,"sample8"),[5032,5103])
        self.assertEqual(sumrange(adj,"original8"),[2247,4852])
        self.assertEqual(sum(r["ready_slot"] for r in adj),5117)
        self.assertEqual(sum(r["received"] for (n,_,_,p),r in tab.items() if n==5 and p==100),441)
        row=adj[0].copy()
        for key,x in (("sample8",[30,10]),("ready1",999),("floor90",[0,0])):
            with self.assertRaises(ValueError):
                validate({**row,key:x},True)

    def test_egress(self):
        rows=shaped()
        for rate,pose,stage in ((28,51,129),(56,2102,2500)):
            a=[r for r in rows if r["kib"]==rate]
            self.assertEqual(sum(r["pose_ack8"] for r in a),pose)
            self.assertEqual(sum(r["ack50"] for r in a),stage)
            self.assertEqual(sum(r["pose_seen"] for r in a),2240)


if __name__=="__main__":
    unittest.main()
