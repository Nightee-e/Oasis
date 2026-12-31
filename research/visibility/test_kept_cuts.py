"""Check necessary cuts against every legal order of small groups."""
from itertools import permutations,product
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import csv
import sys
import unittest

import kept_cuts as c


def possibilities(rows):
    for order in permutations(rows):
        if all(not job.restricted or slot.first for job,slot in zip(order,rows)):
            hits = [job for job,slot in zip(order,rows) if slot.valid]
            yield {x.group for x in hits},{x.group for x in hits if x.even}


class EvidenceTests(unittest.TestCase):
    def test_no_feasible_target_is_excluded(self):
        rng = Random(4627)
        found = 0
        for _ in range(400):
            ticks = {}
            for t in range(rng.randrange(1,4)):
                n = rng.randrange(1,6)
                first = rng.randrange(n+1)
                ticks[t] = [c.Item(g,rng.randrange(2)==1,j<first and rng.randrange(2)==1,
                                    j<first,rng.randrange(2)==1)
                            for j,g in enumerate(rng.sample(list(range(6)),n))]
            full,parity = [c.sets(ticks,i,True) for i in [False,True]]
            possible = [set(),set()]
            for comb in product(*(set((frozenset(x),frozenset(y)) for x,y in possibilities(v))
                                  for v in ticks.values())):
                a,b = [set().union(*items) for items in zip(*comb)]
                if full<=a and parity<=b:
                    possible[0].update(a)
                    possible[1].update(b)
            for mode,old in enumerate((full,parity)):
                for group in c.sets(ticks,mode,False)-old:
                    cut = c.evidence(ticks,full,parity,group,mode)
                    if cut is not None:
                        found += 1
                        self.assertNotIn(group,possible[mode])
                        forced = parity|({group} if mode else set())
                        self.assertLess(c.capacity(ticks,cut,forced),len(cut))
        self.assertGreater(found,100)

    def test_early_position_reserved(self):
        items = [c.Item(0,True,True,True,True),c.Item(1,True,False,False,False)]
        self.assertEqual(c.limits(items),(1,0,1))
        self.assertEqual(c.capacity({0:items},{1},set()),0)


def exercise(src,dst):
    case = unittest.TestCase()
    cert = c.HERE/"kept-cuts.csv"
    with cert.open(newline="") as stream:
        table = list(csv.reader(stream))
    case.assertEqual(table,[c.HEADER]+[list(map(str,r)) for r in c.generate(src)])
    with TemporaryDirectory() as folder:
        changed = Path(folder)/"tampered.csv"
        table[1][4] = table[1][3]
        with changed.open("w",newline="") as stream:
            csv.writer(stream).writerows(table)
        with case.assertRaises(ValueError):
            c.verify(src,dst,changed)
    c.verify(src,dst,cert)


if __name__=="__main__":
    if len(sys.argv)==3 and all(Path(p).is_dir() for p in sys.argv[1:]):
        exercise(*map(Path,sys.argv[1:]))
    else:
        unittest.main()
