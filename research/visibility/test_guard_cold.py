"""Exhaust optional subsets for small cold-start schedules."""
from itertools import product
from pathlib import Path
from random import Random
import sys
import unittest

import guard_cold as c


def brute(rows,mode):
    opt = [i for i,r in enumerate(rows) if r.optional]
    best = -1
    for choice in product((False,True),repeat=len(opt)):
        keep = dict(zip(opt,choice))
        last = recent = 0
        for i,r in enumerate(rows):
            if not keep.get(i,True):
                continue
            t = max(last+c.STEP,r.lo+int(r.optional and mode=="ns1"))
            if r.optional:
                nxt = next((a for a in rows[i+1:] if not a.optional),None)
                if mode=="exact" and nxt and t*c.NS+c.WIDTH>nxt.paid:
                    break
            else:
                if t!=max(recent+c.STEP,r.lo):
                    break
                recent = t
            last = t
        else:
            best = max(best,sum(choice))
    return best


class ColdTests(unittest.TestCase):
    def test_exhaust_options(self):
        rng = Random(246)
        for _ in range(400):
            rows = []
            paid = c.TICK
            for i in range(rng.randrange(1,10)):
                paid += c.WIDTH+rng.randrange(4)*c.NS//2
                rows.append(c.Job(i,bool(rng.randrange(2)),paid))
            for mode in ("exact","ns","ns1"):
                self.assertEqual(c.replay(rows,"test",mode)[2],brute(rows,mode))

    def test_equality(self):
        p = c.NS*10000
        a = [c.Job(0,True,p),c.Job(1,False,p+c.WIDTH)]
        self.assertEqual(c.bounds(a)[0],(10000,10000))
        self.assertEqual(c.replay(a,"test","exact")[2],1)
        self.assertEqual(c.replay(a,"test","ns1")[2],0)

    def test_last_and_intervening(self):
        p = c.TICK
        a = [c.Job(0,True,p),c.Job(1,True,p+c.WIDTH),c.Job(2,False,p+c.TICK),
             c.Job(3,True,p+2*c.TICK)]
        caps = c.bounds(a)
        self.assertEqual(caps[0],caps[1])
        self.assertEqual(caps[3],(c.INF,c.INF))


if __name__=="__main__":
    if len(sys.argv)==2 and Path(sys.argv[1]).is_dir():
        with Path(__file__).with_name("guard-cold.csv").open(newline="") as f:
            table = list(c.csv.reader(f))
        unittest.TestCase().assertEqual(table,[c.FIELDS]+[list(map(str,r)) for r in c.report(Path(sys.argv[1]))])
        print("cold-start pressure and admission counts verified")
    else:
        unittest.main()
