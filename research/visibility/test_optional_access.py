"""Cross-check access bounds by exhaustive finite masks and absolute cold time."""
from collections import Counter
from itertools import combinations
from pathlib import Path
from random import Random
import csv
import sys
import unittest

import optional_access as a


def subsets(ids):
    for n in range(len(ids)+1):
        yield from (set(x) for x in combinations(ids,n))


class AccessTests(unittest.TestCase):
    def test_joint_mask(self):
        rng = Random(123)
        for _ in range(100):
            n = rng.randrange(1,10)
            ids = [(rng.randrange(4),i) for i in range(n)]
            first,second = [{x for x in ids if rng.randrange(2)} for _ in (1,2)]
            changes = [[] for _ in range(n+1)]
            for mask in subsets(ids):
                changes[len(mask)].append(len(a.groups(second & mask))-len(a.groups(first & mask)))
            for k,values in enumerate(changes):
                self.assertEqual(a.common_delta(ids,first,second,k),(min(values),max(values)))

    def test_two_sides(self):
        rng = Random(431)
        for _ in range(40):
            n = rng.randrange(1,8)
            ids = [(rng.randrange(4),i) for i in range(n)]
            usable = {x for x in ids if rng.randrange(2)}
            counts = [sum(g==j for g,c in usable) for j in range(4)]
            outcomes = {(s,r):[] for s in range(n+1) for r in range(5)}
            for s in subsets(ids):
                for r in subsets(range(4)):
                    outcomes[len(s),len(r)].append(len(r & a.groups(usable & s)))
            for (s,r),res in outcomes.items():
                self.assertEqual(a.separate(n,counts,s,r),(min(res),max(res)))

    def test_every_wrap(self):
        for h in range(5,55):
            for k in range(3,h-1):
                options = (set(range(k)),set(range(0,k,2)))
                brute = Counter(tuple(sum((h+(s+g)%h)%3!=0 for g in x)
                                      for x in options) for s in range(h))
                self.assertEqual(a.distribution(options,k,h),brute)


def verify(src,dst):
    case = unittest.TestCase()
    with (a.HERE/"optional-access.csv").open(newline="") as stream:
        case.assertEqual(list(csv.reader(stream)),[a.FIELDS]+[list(map(str,r)) for r in a.report(src,dst)])
    for gate in ("early","original"):
        for path in (src,dst):
            # Independent absolute-time decode, including the service tail.
            phase = (path/"phases.bin").read_bytes()
            slots = (path/"slots.bin").read_bytes()
            raw = (path/(gate+"-rotated.bin")).read_bytes()
            carry = list(map(int,(path/"carry.txt").read_text().split()))
            jobs = []
            for t in range(18062):
                tick = t%9000
                if not tick:
                    pos = 0
                for j in range(slots[tick]):
                    i,b = divmod(11*pos,8)
                    pos += 1
                    g = (int.from_bytes(raw[i:i+3],"little")>>b)&2047
                    if g==2047:
                        continue
                    n = t-(t-phase[g])%100
                    if not 0<=n<18000:
                        continue
                    start = ((100+t)*13888+carry[tick]+j*596)*1000000
                    jobs.append((g,n,t-n>=54,start))
            offered,passed = set(),set()
            boundary = 10**30
            for g,n,opt,start in reversed(jobs):
                if not opt:
                    boundary = start
                elif n<9000:
                    key = g,n//100
                    if (key[1]+g)%2 or (500000+(499999+g)%500000)%3==0:
                        continue
                    offered.add(key)
                    if -(-(start+596000000)//124992)*124992<=boundary:
                        passed.add(key)
            universe,good = a.masks(path,gate)
            case.assertEqual(a.receiver(a.sender(universe)),offered)
            case.assertEqual(a.receiver(a.sender(good)),passed)
            print(gate,path.name,len(offered),len(passed),len(a.groups(passed)))


if __name__=="__main__":
    if len(sys.argv)==3 and all(Path(p).is_dir() for p in sys.argv[1:]):
        verify(*map(Path,sys.argv[1:]))
    else:
        unittest.main()
