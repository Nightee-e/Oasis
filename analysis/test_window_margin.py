"""Check endpoints, independent deadline margins, and reproducibility."""
from pathlib import Path
from itertools import accumulate
from runpy import run_path
import unittest

m = run_path(str(Path(__file__).with_name("window_margin.py")))


class WindowMargin(unittest.TestCase):
    def test_sharp_bound(self):
        for hz,num in ((60,9839),(90,5990)):
            self.assertEqual(m["upper"](hz),(num,num+4))

    def test_skip_four_whole_opportunities_including_wrap(self):
        for hz,_,k,_,samples,slots in m["records"]():
            release = [t for t,n in enumerate(samples*hz) for _ in range(n)]
            actual = [t for t,n in enumerate(slots) for _ in range(n)]
            self.assertEqual(len(actual),hz*k)
            actual.extend([t+len(slots) for t in actual[:5]])
            window = 7*(hz//10)
            self.assertTrue(all(t<=actual[i]<=actual[i+4]<t+window
                                for i,t in enumerate(release)))
            self.assertTrue(any(actual[i+5]>=t+window for i,t in enumerate(release)))

    def test_cycles(self):
        for row in m["records"]():
            hz,size,k,first,samples,slots = row
            peak = 23 if hz==60 else 20
            self.assertEqual(row,m["adaptive"]["generate"](hz,size,k,peak,margin=4))
            self.assertEqual(m["verify"](row),4)
            # Last legal tick of each sample, across the cut. Demand is periodic
            # in 100 ticks, capacity in hz*100. Rotate each by one whole second.
            x = list(accumulate(slots*2,initial=first))
            y = list(accumulate(samples*(2*hz),initial=0))
            window = (hz//10)*7
            self.assertEqual(min(x[j+window]-y[j+1] for j in range(hz*100)),4)
            self.assertEqual(min(y[j]-x[j] for j in range(hz*100)),0)
            self.assertEqual([sum(samples),sum(slots)],[k,k*hz])
            old = next(r for r in m["low"]["records"]() if r[0]==hz)
            with self.assertRaises(ValueError):
                m["verify"](old)


if __name__=="__main__":
    unittest.main()
