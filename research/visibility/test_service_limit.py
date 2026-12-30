"""Recount forced jobs using explicit unrolled generation indices."""
from itertools import product
from pathlib import Path
import unittest

import service_limit as m
from test_floor_check import rows,tables

HERE = Path(__file__).resolve().parent


class LimitTests(unittest.TestCase):
    def test_windows(self):
        gates = dict(tables())
        report = rows(HERE/"service-limit.csv")
        self.assertEqual(len(report),4)
        for gate in ("original","early"):
            lag = gates[gate+"-rotated"]
            group = [x for x in report if x["gate"]==gate]
            self.assertEqual(len(group),2)
            loss = 0
            for row,cert in zip(group,m.cuts(lag)):
                a,b,p,d,q,r = cert
                self.assertEqual(cert,tuple(int(row[k]) for k in
                                 ("left","right","public","forced","capacity","spare")))
                forced = 0
                for j in range(a//100-1,b//100+1):
                    for g,t in enumerate(m.PHASE):
                        nominal = j*100+t
                        forced += a<=nominal+lag[j%90*m.K+g] and nominal+54<=b
                self.assertEqual(d,forced)
                self.assertEqual(divmod((b-a)*m.B-p,596),(q,r))
                self.assertEqual(d-q,int(row["loss"]))
                loss += d-q
            self.assertEqual(m.N-loss,int(group[0]["upper"]))
            self.assertGreaterEqual(m.N-loss,int(group[0]["achieved"]))

    def test_fit_and_edges(self):
        for n,gap in product(range(23),m.GAPS):
            count = 0
            while (count+1)*596+count*gap<=596*n:
                count += 1
            self.assertEqual(count,m.fit(n,gap))
        self.assertEqual(m.fit(22,0),22)
        self.assertEqual(m.fit(22,1),21)
        self.assertEqual(m.fit(1,457),1)
        self.assertEqual(13888-319-22*596,max(m.GAPS))

    def test_optimality_columns(self):
        report = rows(HERE/"service-gap.csv")
        for gate in ("original","early"):
            data = [r for r in report if r["gate"]==gate]
            self.assertEqual([int(r["gap"]) for r in data],m.GAPS)
            prior = m.N
            for r in data:
                total = int(r["optimal"])
                self.assertEqual(total,m.N-int(r["forced"])+int(r["capacity"]))
                self.assertLessEqual(total,min(prior,int(r["positions"])))
                prior = total

    def test_adjacent_pairs(self):
        for n in range(10):
            minima = [n+1]*(n+1)
            for v in product((0,1),repeat=n):
                j = sum(v)
                minima[j] = min(minima[j],sum(a*b for a,b in zip(v,v[1:])))
            self.assertEqual(minima,[max(0,2*j-n-1) for j in range(n+1)])


if __name__=="__main__":
    unittest.main()
