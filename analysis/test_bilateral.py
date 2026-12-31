"""Independent small enumerations of legal schedules under two nested masks."""
from itertools import permutations, product
from pathlib import Path
from random import Random
import sys
import unittest

import bilateral as b
import coverage_pairs as check
import access_positions as pos


class BilateralTests(unittest.TestCase):
    def test_protect_original_pair_despite_possible_new_group(self):
        # Moving the sole even-parity job for group 0 would improve full coverage.
        item = b.f.Item
        ticks = [[item(0,0,False,True,False),item(1,1,False,True,True)],
                 [item(2,0,False,True,False)]]
        for first in (0,1):
            self.assertEqual(b.choose(ticks,{0},first),{1})

    def test_exhaustive_agreement(self):
        rng = Random(803)
        for _ in range(240):
            ticks,options = [],[]
            parity = set()
            start = 0
            for _ in range(rng.randrange(1,4)):
                n = rng.randrange(1,6)
                prefix = rng.randrange(n+1)
                tick = [b.f.Item(start+i,g,i<prefix and rng.choice([True,False]),
                                 i<prefix,rng.choice([True,False]))
                        for i,g in enumerate(rng.sample(range(5),n))]
                ticks.append(tick)
                start += n
                parity.update(r.slot for r in tick if rng.randrange(2))
                options.append({frozenset(r.slot for d,r in zip(tick,order) if d.blocked)
                                for order in permutations(tick)
                                if all(d.first or not r.tight for d,r in zip(tick,order))})
            rows = [r for tick in ticks for r in tick]
            old = {r.slot for r in rows if r.blocked}
            def labels(lost):
                return [{r.group for r in rows if r.slot not in lost
                         and (not j or r.slot in parity)} for j in (0,1)]
            before = labels(old)
            def score(lost):
                after = labels(lost)
                if any(x-y for x,y in zip(before,after)):
                    return (-1,-1,0)
                return len(after[first]),len(after[1-first]),-len(lost-old)
            for first in (0,1):
                best = max(score(set().union(*p)) for p in product(*options))
                got = b.choose(ticks,parity,first)
                self.assertEqual(score(got),best)
                plan = b.f.order(ticks,got)
                self.assertEqual({plan[i] for i in old},got)


def verify(src,dst):
    case = unittest.TestCase()
    for i,gate in enumerate(("original","early")):
        full,partial,common,only,exclusive,shared = check.KEPT[i]
        old,new = [pos.slots(p,gate) for p in (src,dst)]
        slots = old.keys()&new.keys()
        case.assertTrue(all(old[h]==new[h] for h in slots))
        case.assertEqual({k for k,v in old.values()},{k for k,v in new.values()})
        for m,(p,records) in enumerate(((src,old),(dst,new))):
            _,good = b.a.masks(p,gate)
            approved = b.a.receiver(b.a.sender(good))
            case.assertEqual(len(good),(600,747)[i])
            case.assertEqual(len(approved),shared+exclusive[m])
            case.assertEqual(len(b.a.groups(good)),full[m])
            case.assertEqual(len(b.a.groups(approved)),partial[m])
            case.assertEqual(len(records.keys()-slots),only*4)
            case.assertEqual(len(pos.hits(records,slots)),common[m]*4)
            case.assertEqual(sum(pos.hits(records,slots).values()),shared*4)
            case.assertEqual(sum(pos.hits(records,records.keys()-slots).values()),exclusive[m]*4)
        print(gate,"identical shared assignments",len(slots))


if __name__=="__main__":
    if len(sys.argv)==3 and all(Path(p).is_dir() for p in sys.argv[1:]):
        verify(*map(Path,sys.argv[1:]))
    else:
        unittest.main()
