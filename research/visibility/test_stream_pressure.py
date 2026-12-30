from functools import lru_cache
from itertools import product
from math import gcd
import unittest

import low_peak as l
import peak_replay as p
import wire_pressure as w


class PressureTest(unittest.TestCase):
    def test_fluid(self):
        # Exhaustive alternative for six unit arrivals competing for three ticks.
        @lru_cache(None)
        def best(jobs,capacity):
            if not jobs:
                return 0
            release,end = jobs[0]
            options = [best(jobs[1:],capacity)]
            for i in range(release,min(end,len(capacity))):
                if capacity[i]:
                    left = tuple(n-(j==i) for j,n in enumerate(capacity))
                    options.append(1+best(jobs[1:],left))
            return max(options)
        for x,y,z in product(product(range(3),repeat=3),product(range(3),repeat=3),[1,2,3]):
            jobs = tuple((i,i+z) for i,n in enumerate(x) for _ in range(n))
            self.assertEqual(w.fluid(x,y,z),sum(x)-best(jobs,y))
        self.assertEqual(w.intact([3],[0],[1,1],2,2),(1,3))
        self.assertEqual(w.fluid([3,0],[2,2],2),0)
        self.assertEqual(w.intact([2,1],[0,0],[1,1],2,2),(0,0))

    def test_peaks(self):
        for r in l.records():
            h = r[0]
            start,stop,work,cap,length,missing,demand = l.witness(h)
            peak = l.CASES[h][1]
            self.assertEqual((length,missing,cap,demand),
                             (793,7,9843,9846) if h==60 else (487,13,5994,6003))
            self.assertEqual(l.a["generate"](h,r[1],1250,peak),r)
            self.assertEqual(l.a["verify"](*r)[0],peak)
            self.assertEqual(r[3],0)
        for name,hit in [("peak",447583),("low",447044)]:
            rows = p.f["rows"](p.HERE/f"{name}-mac.csv")
            p.audit(rows)
            self.assertEqual(sum(r["received"] for r in rows),1_500_000)
            self.assertEqual(sum(r["fixed"] for r in rows if r["hz"]==90 and r["adaptive"]==1),hit)
        self.assertEqual(sum(r["fixed"] for r in rows if r["hz"]==90 and r["adaptive"]==2),448068)

    def test_measured_control(self):
        data = w.traces(w.ROOT,"ninety",90,1000000,True)
        inner = [x for pair in data for side in pair for x in side[1:-1]]
        self.assertEqual((len(inner),max(inner),sum(x>596 for x in inner)),(1152,1118,18))
        self.assertEqual(sum(max(x-596,0) for x in inner),2163)
        for method,want in [("mixed",[5629,677009,347991,158711,597]),
                            ("shift",[5629,677009,3289,0,0])]:
            rows = [w.scenario([r[side] for r in data],90,2,method,-1) for side in (0,1)]
            self.assertEqual([sum(r[i] for r in rows) for i in (5,7,10,11,12)],want)

    def test_all_offsets(self):
        rows = p.f["rows"](p.HERE/"wire-shift.csv")
        self.assertEqual([(r["stride"],r["side"]) for r in rows],
                         [(i,s) for i in range(144) if gcd(i,144)==1 for s in (0,1)])
        pairs = list(zip(rows[::2],rows[1::2]))
        self.assertEqual(sum(x["fifo_miss_jobs"]+y["fifo_miss_jobs"]==0 for x,y in pairs),41)
        for x,y in pairs:
            self.assertEqual(x["over_B"]+y["over_B"],677009)
            self.assertEqual(x["over_jobs"]+y["over_jobs"],5629)
            self.assertGreater(x["pooled_over_B"]+y["pooled_over_B"],0)
            for r in [x,y]:
                self.assertTrue(0<=r["fluid_miss_B"]<=min(r["fifo_miss_B"],r["pooled_over_B"]))
            self.assertEqual(x["fluid_miss_B"]+y["fluid_miss_B"]>0,
                             x["fifo_miss_jobs"]+y["fifo_miss_jobs"]>0)


if __name__=="__main__":
    unittest.main()
