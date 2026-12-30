"""Exhaust small cyclic assignment instances and verify generated full-size tables."""
from itertools import product
from pathlib import Path
from random import Random
import csv
import sys
import unittest

import nested_service as m


def brute(base,windows):
    old = {i:h for h,i in enumerate(base) if i!=-1}
    n = len(base)
    possible = set()
    def walk(i,slots):
        if i==n:
            moved = sum(slots[k]!=t for k,t in old.items())
            possible.update(slots)
            return len(slots),-moved
        best = (-1,-n)
        if i not in old:
            best = walk(i+1,slots)
        for h in range(*windows[i]):
            if h%n in slots.values():
                continue
            slots[i] = h%n
            best = max(best,walk(i+1,slots))
            del slots[i]
        return best
    total,neg = walk(0,{})
    return total,-neg,possible


class NestedTests(unittest.TestCase):
    def trial(self,base,windows):
        total,moves,possible = brute(base,windows)
        result,prices = m.fast_solve(base,windows,total)
        self.assertEqual(len(base)-result.count(-1),total)
        self.assertEqual(m.dual(windows,base,result,prices),moves)
        _,closed,_ = m.closure(base,windows)
        self.assertEqual({i for i,c in enumerate(closed) if not c or i in base},possible)

    def test_three_positions(self):
        # All circular windows on a three-position ring with a fixed first job.
        choices = [(0,0)]+[(a,a+n) for a in range(3) for n in (1,2)]+[(0,3)]
        for w in product(choices,repeat=3):
            if any(t%3==0 for t in range(*w[0])):
                self.trial([0,-1,-1],w)

    def test_different_loads(self):
        rng = Random(2026)
        for n in range(1,7):
            for _ in range(50):
                base = [-1]*n
                windows = []
                for i in range(n):
                    a = rng.randrange(n)
                    b = a+rng.randrange(n+1)
                    windows.append((a,b))
                    options = [h%n for h in range(a,b) if base[h%n]==-1]
                    if options and rng.randrange(2):
                        base[rng.choice(options)] = i
                self.trial(base,windows)

    def test_reject_damage(self):
        base = [0,1,-1]
        w = [(0,2),(1,3),(0,1)]
        plan,prices = m.fast_solve(base,w,3)
        self.assertEqual(m.dual(w,base,plan,prices),2)
        with self.assertRaisesRegex(ValueError,"price bound"):
            m.dual(w,base,plan,[0]*4)
        with self.assertRaisesRegex(ValueError,"missing mandatory"):
            m.dual(w,base,[2,0,0],prices)
        with self.assertRaisesRegex(ValueError,"eligibility"):
            m.dual(w,base,[1,0,2],prices)


def verify(root,out):
    with Path(__file__).with_name("nested-service.csv").open(encoding="ascii",newline="") as f:
        report = list(csv.reader(f))
    m.check(report[0]==m.FIELDS and len(report)==3,"report")
    for gate,expected in zip(("early","original"),report[1:]):
        data = m.inputs(root,gate)
        stem = gate+"-rotated"
        for file in ("phases.bin","carry.txt","slots.bin",stem+"-bounds.bin"):
            m.check((out/file).read_bytes()==(root/"spread-1000"/file).read_bytes(),"context")
        raw = (out/(stem+".bin")).read_bytes()
        prices = (out/(stem+"-prices.bin")).read_bytes()
        stats = m.audit(data,raw,prices)
        m.check([gate,*map(str,stats)]==expected,"publication")
        print(gate,*stats)


if __name__=="__main__":
    if len(sys.argv)==3 and all(Path(p).is_dir() for p in sys.argv[1:]):
        verify(*map(Path,sys.argv[1:]))
    else:
        unittest.main()
