import csv
import io
from itertools import combinations
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import erasure_clock as ec


class Guarantee(unittest.TestCase):
    def test_ceiling(self):
        high = (306,290,262,235,207,179,151,124,96,68,40,12)
        for e,k in enumerate(high):
            n, q = ec.bounds(e)
            self.assertEqual(n, k)
            reserve = 125000000-10010*40*224-4*(70+50+500+5000)*64
            volume = 596*((79+e)*k+(34+e)*(1250-k))
            self.assertLessEqual(volume+40*q, reserve)
            if e:
                self.assertGreater(volume+45*596, reserve)
                self.assertGreater(volume+40*(q+1), reserve)
            else:
                self.assertGreater((k+1)*29, 40*222)
                self.assertGreater(k*29, 40*((132760-q-1)//596))
        for e in (-1,12,True):
            with self.assertRaises(ValueError):
                ec.bounds(e)

    def test_sample_ids_and_release(self):
        # Directly check durations, counts and releases independent of verify().
        for e in range(12):
            with self.subTest(loss=e):
                k, q = ec.bounds(e)
                plan, phases = ec.build(e)
                seen = [set() for _ in phases]
                last_ns = 1000000
                guards = []
                check_guard = False
                for start,kind,g,n,size,at,due in plan:
                    self.assertEqual(start % 9, 0)
                    if check_guard:
                        guards.append(start//9-last_ns)
                    self.assertGreaterEqual(start//9,last_ns)
                    last_ns = start//9+n*size*8
                    check_guard = kind == "stage" and g == 0
                    if kind == "pose":
                        cycle = at//100000000
                        self.assertTrue(0 <= cycle < 90)
                        self.assertNotIn(cycle,seen[g])
                        seen[g].add(cycle)
                        sample = (100*cycle+25*(g%4)+16)*1000000+9*phases[g]
                        self.assertEqual(at,sample)
                        self.assertGreaterEqual(start,sample+9000000)
                        self.assertLessEqual(last_ns*9,sample+63000000)
                    else:
                        self.assertGreaterEqual(start,at+9000000)
                        self.assertLessEqual(last_ns*9,at+180000000)
                self.assertEqual(last_ns,1001000000)
                self.assertEqual(guards,[q*8]*40)
                for g,row in enumerate(seen):
                    self.assertEqual(len(row),(79 if g<k else 34)+e)

    def test_worst_erasures_by_exhaustion(self):
        # Enumerate failures on a deliberately uneven cyclic schedule.
        seq = [(0,10000),(1,11000000),(7,78000000),(29,326000000),
               (40,445000000),(83,927000000),(89,990000000)]
        for e in range(4):
            gaps, misses = [], []
            for kept in combinations(seq,len(seq)-e):
                after = kept[1:]+((kept[0][0]+90,kept[0][1]+1000000000),)
                gaps.extend(b-a for (_,a),(_,b) in zip(kept,after))
                misses.extend(v-u-1 for (u,_),(v,_) in zip(kept,after))
            safe, run, gap = ec.impact(seq,e)
            self.assertEqual((run,gap),(max(misses),max(gaps)))
            if e:
                # Every outage can be slid right up to its first packet's end.
                ends = [t for _,t in seq]
                doubled = ends+[t+1000000000 for t in ends]
                def hits(length):
                    return max(sum(2*(t-4768)<2*(y+length)-1 and 2*t>2*y-1
                                   for t in doubled) for y in ends)
                self.assertEqual(hits(safe),e)
                self.assertGreater(hits(safe+1),e)

    def test_export(self):
        data = io.StringIO()
        ec.export(*ec.build(1), data)
        raw = data.getvalue()
        plan, phases = ec.load(io.StringIO(raw))
        self.assertEqual(ec.audit(1, plan, phases)[:5], [1,290,2320000000,56800,472])
        rows = list(csv.reader(io.StringIO(raw)))
        pose = next(r for r in rows if r[1] == "pose")
        pose[-1] = str(int(pose[-1])+1)
        bad = io.StringIO()
        csv.writer(bad).writerows(rows)
        bad.seek(0)
        with self.assertRaisesRegex(ValueError, "changed phase"):
            ec.load(bad)
        with self.assertRaises(ValueError):
            ec.audit(2,plan,phases)
        # Remove one byte of the equal control allowance. Motion remains timely.
        plan[1] = (plan[1][0]-72,*plan[1][1:])
        with self.assertRaisesRegex(ValueError, "guard"):
            ec.audit(1,plan,phases)


if __name__ == "__main__":
    unittest.main()
