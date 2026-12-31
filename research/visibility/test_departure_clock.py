from itertools import combinations_with_replacement, permutations
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import departure_clock as clock
import departure_bounds as bounds


class Departure(unittest.TestCase):
    def test_wait(self):
        now = [0]
        def sleep(dt):
            self.assertGreater(dt,0)
            now[0] += round(dt*10**9)
        self.assertEqual(clock.wait(20_000_000,"staged",lambda:now[0],sleep),4)
        self.assertEqual(now[0],20_000_000)
        self.assertEqual(clock.wait(10_000_000,"staged",lambda:now[0],sleep),0)
        self.assertEqual(clock.wait(25_000_000,"single",lambda:now[0],sleep),1)

    def test_schedule(self):
        times = clock.fixture["schedule"]()
        self.assertEqual(len(times),676)
        self.assertEqual([sum(t//4000000000==j for t in times) for j in range(3)],
                         [136,180,360])
        self.assertEqual(len(clock.fixture["samples"]("mac")),3)

    def test_matching(self):
        seq = list(combinations_with_replacement(range(4),4))
        for a in seq:
            for b in seq:
                outcomes = [sum(x+y<=3 for x,y in zip(a,p)) for p in permutations(b)]
                self.assertEqual(bounds.paired(a,b,False,3),min(outcomes))
                self.assertEqual(bounds.paired(a,b,True,3),max(outcomes))

    def test_joint(self):
        ms = 1000000
        data = bounds.paired_counts([ms,ms,ms,ms],[ms,2*ms,3*ms,0],[9*ms,10*ms,0,0])
        self.assertEqual(data,dict(planned=4,sent=3,late1=1,ack=2,call_ack8=2,planned_ack8=1))
        with self.assertRaises(ValueError):
            bounds.paired_counts([3],[4],[2])

    def test_quantile_constraints(self):
        for seq in combinations_with_replacement((1,8000000,8000001,10000000),6):
            timely = sum(x<=8000000 for x in seq)
            lo,hi = bounds.ranks(6,{50:seq[2],95:seq[-1],100:seq[-1]},timely)
            self.assertTrue(all(a<=b<=c for a,b,c in zip(lo,seq,hi)))
            for x in (lo,hi):
                self.assertEqual((x[2],x[-1]),(seq[2],seq[-1]))
                self.assertEqual(sum(t<=8000000 for t in x),timely)
        with self.assertRaises(ValueError):
            bounds.ranks(10,{50:3,95:6,100:9},8)


if __name__=="__main__":
    unittest.main()
