from copy import deepcopy
import unittest

import adaptive_slots as a
import bundle_bounds as b


class AdaptiveTest(unittest.TestCase):
    def test_covers_all_phases(self):
        # Half-open sample windows. Each can only use slots inside its service window.
        for hz,intervals,cycles in [
            (60,[(5525,6325,6366)],8),
            (90,[(3978,5158,5229),(8658,9478,9549)],20),
        ]:
            counts = [0]*100
            for start,end,deadline in intervals:
                for t in range(start,end):
                    self.assertLessEqual(t+7*(hz//10),deadline)
                    counts[t%100] += 1
            self.assertEqual(counts,[cycles]*100)

    def test_limits(self):
        self.assertEqual(a.cuts(60,811),(11063,8,[(8544320,10888)]))
        self.assertEqual(a.cuts(60,898),(9994,8,[(8544320,9833)]))
        self.assertEqual(a.cuts(90,811),(18389,20,[(8541120,10891),(6293120,7498)]))
        self.assertEqual(a.cuts(90,597),(24981,20,[(8541120,14795),(6293120,10186)]))
        self.assertEqual(b.groups(10000,151,8),1382)
        self.assertEqual(b.groups(10000,152,8),1383)
        self.assertEqual(b.threshold(10000,8,1382),151)

    def test_tables(self):
        for hz in (60,90):
            rows = list(a.records(hz))
            self.assertEqual([r[:3] for r in rows],[k for k in a.CASES if k[0]==hz])
            for row in rows:
                self.assertEqual(a.generate(*row[:3]),row)
                _,_,_,even,_,odd,_ = a.verify(*row)
                self.assertEqual((even,odd),(179265,178377))
                # Independent cumulative service test across both sides of the seam.
                f,size,k,first,phases,services = row
                total = first
                for t,n in enumerate(services):
                    before = (t//100)*k+sum(phases[:t%100])
                    due = t+1-7*(f//10)
                    minimum = (due//100)*k+sum(phases[:due%100])
                    self.assertLessEqual(total,before)
                    self.assertGreaterEqual(total,minimum)
                    total += n
                self.assertEqual(total,first+f*k)
                bad = deepcopy(row)
                bad[5][0] = -1
                with self.assertRaises(ValueError):
                    a.verify(*bad)
                with self.assertRaises(ValueError):
                    a.verify(f,size,k,first+2*k,phases,services)
                with self.assertRaises(ValueError):
                    a.verify(f,size,k,first-2*k,phases,services)
                with self.assertRaises(ValueError):
                    a.verify(f,size+100,k,first,phases,services)

    def test_small_carry(self):
        starts,crosses,idle = a.residual([0]*3,[1,1,1],1000,798)
        self.assertEqual((starts,crosses,idle),([1,0,0],[True,False,False],286))
        # If an arriving block would conflict with the next tick, it cannot begin.
        self.assertEqual(a.residual([0]*2,[1,1],1000,841),([0,0],[False,False],318))


if __name__=="__main__":
    unittest.main()
