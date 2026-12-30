from functools import lru_cache
from itertools import product
from pathlib import Path
import unittest

import audit_pose_udp as a
import bundle_bounds as b
import trunk_plan as p
import trunk_replay as r


class TestBundles(unittest.TestCase):
    def test_class_extreme(self):
        @lru_cache(None)
        def brute(n,d,g):
            if d == 1:
                return (n+g-1)//g
            return max((m+g-1)//g+brute(n-m,d-1,g) for m in range(1,n-d+2))
        for n,g in product(range(1,18),range(1,10)):
            for d in range(1,n+1):
                self.assertEqual(brute(n,d,g),b.groups(n,d,g))
            for cap in range(n+1):
                attainable = [d for d in range(1,n+1) if brute(n,d,g)<=cap]
                self.assertEqual(max(attainable,default=0),b.threshold(n,g,cap))

    def test_pose_bound(self):
        self.assertGreater(b.minimum_bits(),110)
        self.assertLess(b.minimum_bits(),111)
        # Use integers for the volume proof across 10,000 simultaneous independent poses.
        self.assertGreater(64_000_000**3*4_000_001**6,2**110*2001**9)
        self.assertGreater(10_000*110,8*132760)

    def test_all_certificates(self):
        lines = (b.ROOT/"bundle-inputs.csv").read_text().splitlines()
        results = a.read_csv(b.ROOT/"bundle-results.csv")
        self.assertEqual(len(results),12)
        self.assertEqual(len(lines),12)
        for data,out in zip(lines,results):
            extra,hz,delay,d,g,quota,*q = map(int,data.split(","))
            self.assertEqual(len(q),50 if hz==60 else 100)
            self.assertEqual(sum(q),quota)
            self.assertEqual(b.best(hz,delay,extra),(d,g,quota,extra+16*g))
            self.assertEqual(list(out.values())[:7],[extra,hz,delay,d,g,quota,extra+16*g])
            self.assertEqual(out["opportunities"],411640+quota*hz//2)
            self.assertGreaterEqual(out["min_ticks"],0)
        for header in b.HEADERS:
            self.assertEqual(b.best(90,1,header)[0],0)

    def test_staging(self):
        self.assertIsNone(p.schedule(15))
        for lag,peak in ((12,115),(14,230)):
            q = p.schedule(lag)
            self.assertEqual((max(q),sum(q)),(peak,1250))
            self.assertEqual(r.phases(lag),[i for i,x in enumerate(q) for _ in range(x)])

    def test_greedy(self):
        # Compare against exhaustive partial assignments to three slots.
        slots = [0,5000,10000]
        cases = [(0,4032),(1,9032),(0,14032),(5100,10000),(6000,14031)]
        def optimum(jobs,remaining):
            if not remaining:
                return 0
            t = remaining[0]
            rest = remaining[1:]
            return max([optimum(jobs,rest)]+[1+optimum(jobs[:i]+jobs[i+1:],rest)
                       for i,(x,y) in enumerate(jobs) if x<=t and y>=t+r.DURATION])
        for jobs in product(cases,repeat=4):
            self.assertEqual(r.serve(list(jobs),slots),optimum(jobs,slots))

    def test_local_counters(self):
        first = a.audit()
        self.assertEqual(len(first),8)
        paired = a.audit(paired=True)
        for short,poses in enumerate((4727424,4800000)):
            self.assertEqual(8*sum(row["timely"] for row in paired[8,1,1,short]),poses)
        rows = a.read_csv(b.ROOT/"trunk-mac.csv")
        self.assertEqual(len(rows),16)
        for v in rows:
            self.assertEqual(v["local_8ms"],paired[8,1,1,v["short"]][v["pair"]]["timely"])
            self.assertTrue(v["fixed_8ms"]<=v["pooled_8ms"]<=v["local_8ms"])
        plans = a.read_csv(b.ROOT/"trunk-shift-mac.csv")
        self.assertEqual(len(plans),18)
        for lag,static,pooled in ((3,255331,328999),(12,450000,450000),(14,450000,450000)):
            group = [v for v in plans if v["lag"]==lag]
            self.assertEqual({v["trial"] for v in group},set(range(6)))
            self.assertEqual(sum(v["fixed_8ms"] for v in group),static)
            self.assertEqual(sum(v["pooled_8ms"] for v in group),pooled)
            for v in group:
                self.assertTrue(0<=v["call_late"]<=v["ready_late"]<=75000)
                if lag!=3:
                    self.assertEqual((v["worst_group"],v["perfect_groups"]),(60,1250))
                    self.assertLess(v["max_ns"]*3,lag*1_000_000)


if __name__ == "__main__":
    unittest.main()
