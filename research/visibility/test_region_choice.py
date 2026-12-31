"""Independent port enumeration, assignment enumeration and checks of frozen observations."""
from collections import Counter
from itertools import product
from pathlib import Path
from random import Random
import csv
import sys
import unittest

import access_cross as cross
import access_positions as slots
import region_choice as c

HERE = Path(__file__).resolve().parent


def table(name):
    with (HERE/(name+".csv")).open(newline="") as f:
        return list(csv.reader(f))


class RegionTests(unittest.TestCase):
    def test_exhaust_choices(self):
        rng = Random(272)
        for _ in range(220):
            half = rng.randrange(2,10)
            changes = [rng.randrange(-2,4) for _ in range(half)]
            eligible = [rng.randrange(2) for _ in range(half)]
            edges = [(rng.randrange(half),rng.randrange(half)) for _ in range(rng.randrange(9))]
            best = set()
            for mask in product(range(2),repeat=half):
                if any(v and d<0 for v,d in zip(mask,changes)):
                    continue
                # Forward only. Count over-capacity targets by physical position.
                collisions = 0
                for edge in edges:
                    targets = Counter((i+edge[v])%half for i,v in enumerate(mask))
                    collisions += sum(eligible[j] and n>1 for j,n in targets.items())
                self.assertEqual(c.count_links(mask,edges,eligible),collisions)
                if not collisions:
                    best.update(i for i,v in enumerate(mask) if v)
            pick,_ = c.closure(changes,set(edges),eligible)
            self.assertEqual({i for i,v in enumerate(pick) if v},best)

    def test_mixed_reports(self):
        for machine in ("mac","windows"):
            root = HERE if machine=="mac" else HERE.parents[1]/"analysis"
            data = cross.read(root/("access-"+machine+".csv"))
            self.assertEqual(table("access-cross-"+machine),
                             [cross.FIELDS]+[list(map(str,row)) for row in cross.report(data)])
            for field in ("common_ok","only","gain_slot","w_timely","alternate"):
                broken = [dict(r) for r in data]
                broken[1][field] += 99999
                with self.assertRaises(ValueError):
                    list(cross.report(broken))


def verify(src,dst):
    case = unittest.TestCase()
    for module,filename in ((slots,"access-positions"),(c,"region-choice")):
        case.assertEqual(table(filename),[module.FIELDS]+[list(map(str,row))
                                                        for row in module.report(src,dst)])
    old,new = [c.candidates(root,"original",True) for root in (src,dst)]
    case.assertEqual((old[62785],new[62785]),(1233,1235))
    a,b = set(old.values()),set(new.values())
    diff = c.gains(b-a,a-b,c.K,c.HALF,True)
    case.assertEqual((diff[0],diff[2]),(6,-2))
    case.assertTrue(c.a["accepts"](0,1235))
    # Independent synchronous forward checks. X is a bitset of sources
    # still allowed to install the new version. Required edges are recomputed
    # by rotating the feasible target mask, not by traversing predecessors.
    n = c.HALF
    def bits(test):
        buf = bytearray(n//8)
        for i in range(n):
            if test(i):
                buf[i//8] |= 1<<(i%8)
        return int.from_bytes(buf,"little")
    all_bits = (1<<n)-1
    def pull(x,step):
        k = step%n
        return (x>>k)|((x<<(n-k))&all_bits)
    x = bits(lambda i:diff[i]>=0)
    enabled = bits(lambda j:(c.HALF+j)%3!=0)
    edges = [(old[h],new[h]) for h in old.keys()&new.keys() if old[h]!=new[h]]
    case.assertEqual(len(edges),7)
    conflicts = sum(bin(x & pull(enabled,h) & ~pull(x,h-g)).count("1") for g,h in edges)
    case.assertEqual(conflicts,499389)
    for _ in range(23):
        case.assertNotEqual(x,0)
        before = x
        for g,h in edges:
            x &= ~pull(enabled,h) | pull(before,h-g)
    case.assertEqual(x,0)
    print("mixed original: 7 transitions, 499389 conflicts, all sources excluded in 23 steps")


if __name__=="__main__":
    if len(sys.argv)==3 and all(Path(p).is_dir() for p in sys.argv[1:]):
        verify(*map(Path,sys.argv[1:]))
    else:
        unittest.main()
