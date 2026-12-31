"""Recompute paired-position bounds. Reject broken pair alignment and arithmetic."""
from itertools import product
from pathlib import Path
import csv
import unittest

import coverage_cross as c


class CrossTests(unittest.TestCase):
    def test_published(self):
        folder = Path(__file__).parent
        with (folder/"coverage-cross-mac.csv").open(newline="") as f:
            actual = list(csv.reader(f))
        data = c.read(folder/"coverage-mac.csv")
        self.assertEqual(actual,[c.FIELDS]+[list(map(str,r)) for r in c.report(data)])
        with (folder/"coverage-cross-windows.csv").open(newline="") as f:
            windows = list(csv.reader(f))
        second = c.read(folder.parents[1]/"analysis"/"coverage-windows.csv")
        self.assertEqual(windows,[c.FIELDS]+[list(map(str,r)) for r in c.report(second)])
        with self.assertRaises(ValueError):
            list(c.report(data[::-1]))
        for field in ("s0","steady","over192","w_gate","alternate","gain_slot"):
            invalid = [dict(r) for r in data]
            invalid[0][field] = 999999
            with self.assertRaises(ValueError):
                list(c.report(invalid))

    def test_identity_and_count_bounds(self):
        # Three optional slots per second. Some positions belong to the same
        # group, and only one group changes. Enumerate all paired successes.
        for x,y in product(range(64),repeat=2):
            def scores(mask,labels):
                hits = {(i//3,labels[i%3]) for i in range(6) if mask>>i&1}
                steady = {g for s,g in hits if (1-s,g) in hits}
                return len(hits),len(steady)
            def row(mask,labels,other):
                a,b = scores(mask,labels)
                u,v = scores(mask,other)
                return dict(covered=a,steady=b,alternate=u,alt_steady=v)
            old,new = [0,0,1],[0,2,1]
            pair = row(x,old,new),row(y,new,old)
            for m,n in (("covered","alternate"),("steady","alt_steady")):
                delta,a,b,e,f = next(c.decompose([pair],m,n))
                self.assertEqual(delta,a+f)
                self.assertEqual(delta,b+e)
                for d in (e,f):
                    self.assertLessEqual(d,bin(y & ~x).count("1"))
                    self.assertGreaterEqual(d,-bin(x & ~y).count("1"))


if __name__=="__main__":
    unittest.main()
