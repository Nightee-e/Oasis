"""Check the group objective by enumerating within-tick permutations."""
from collections import Counter
import csv
from itertools import permutations,product
from pathlib import Path
from random import Random
import sys
import unittest

import optional_fair as f


def score(ticks,base,losses):
    gain = Counter(x.group for t in ticks for x in t if x.slot not in losses)
    shift = sum(not x.blocked and x.slot in losses for t in ticks for x in t)
    return len(gain),sorted(b+gain[g] for g,b in base.items()),-shift


class FairTests(unittest.TestCase):
    def test_small(self):
        rng = Random(317)
        for _ in range(400):
            base = {g:rng.randrange(79,86) for g in range(5)}
            ticks = []
            choices = []
            h = 0
            for _ in range(rng.randrange(1,5)):
                n = rng.randrange(1,6)
                limit = rng.randrange(n+1)
                tick = [f.Item(h+i,g,i<limit and bool(rng.randrange(2)),i<limit,
                               bool(rng.randrange(2)))
                        for i,g in enumerate(rng.sample(list(base),n))]
                h += n
                ticks.append(tick)
                choices.append({frozenset(r.slot for r,s in zip(order,tick) if s.blocked)
                                for order in permutations(tick)
                                if all(not r.tight or s.first for r,s in zip(order,tick))})
            top = max(score(ticks,base,set().union(*options)) for options in product(*choices))
            losses = f.choose(ticks,base)
            self.assertEqual(score(ticks,base,losses),top)
            f.coverage_cut(ticks,losses)
            perm = f.order(ticks,losses)
            for tick in ticks:
                by_slot = {r.slot:r for r in tick}
                for r in tick:
                    job = by_slot[perm[r.slot]]
                    self.assertEqual(r.blocked,job.slot in losses)
                    self.assertTrue(r.first or not job.tight)

    def test_tight_job_moves_an_unchanged_group(self):
        tick = [f.Item(0,0,True,True,False),f.Item(1,1,False,True,True),
                f.Item(2,2,False,False,True)]
        self.assertEqual(f.order([tick],{0,1}),{0:2,1:0,2:1})

    def test_detect_nonoptimal_flow(self):
        g = f.Flow()
        g.edge(0,1,1,10)
        g.edge(0,1,1,0)
        g.edges[0][2] = 0
        g.edges[1][2] = 1
        with self.assertRaises(ValueError):
            g.verify(1)


def verify(src,dst):
    case = unittest.TestCase()
    with (f.HERE/"optional-fair.csv").open(newline="") as stream:
        lines = list(csv.DictReader(stream))
    case.assertEqual([row["gate"] for row in lines],["early","original"])
    for record in lines:
        gate = record["gate"]
        counts = (src/"slots.bin").read_bytes()
        starts = f.m["m"]["clock"](counts,list(map(int,(src/"carry.txt").read_text().split())))
        def read(root):
            return f.m["ids"]((root/(gate+"-rotated.bin")).read_bytes(),starts,counts,
                              (root/(gate+"-rotated-bounds.bin")).read_bytes())
        old,new = read(src),read(dst)
        after = [r for r,_ in f.q["load"](dst,gate)]
        before = [r for r,_ in f.q["load"](src,gate)]
        case.assertEqual([r[:4] for r in after],[r[:4] for r in before])
        optional = {r.position for r in after if r.optional}
        case.assertTrue(all(a==b or i in optional for i,(a,b) in enumerate(zip(old,new))))
        # A direct comparison with the next mandatory start, without running the flow.
        next_required = starts[next(r.position for r in after if not r.optional)]+9000*f.B
        held = set()
        times = f.q["forward"](after,f.S,f.P,192)
        reserve = f.P
        for job,t in reversed(list(zip(after,times))):
            if not job.optional:
                next_required = starts[job.position]
                continue
            limit = ((100*f.B+next_required)*f.BYTE)//f.NS
            if limit<job.lo:
                held.add(job.position)
            else:
                reserve = min(reserve,limit-t)
        case.assertEqual(reserve,int(record["min_margin_ns"]))
        subset = set(map(int,record["cut_groups"].split()))
        capacity = 0
        h = 0
        for tick,n in enumerate(counts):
            case.assertEqual(sorted(old[h:h+n]),sorted(new[h:h+n]))
            indices = [i for i in range(h,h+n) if i in optional]
            h += n
            if not indices:
                continue
            # Count the subset's best possible coverage of this tick by
            # enumerating the number of early-only jobs occupying good slots.
            by_type = Counter(((tick-f.m["PHASE"][new[i]%f.K])%100==58,
                               new[i]%f.K in subset) for i in indices)
            early = [i for i in indices if 2*(starts[i]%f.B+596)<=f.B]
            good = sum(i not in held for i in indices)
            low = max(0,by_type[True,True]+by_type[True,False]-sum(i in held for i in early))
            high = min(by_type[True,True]+by_type[True,False],sum(i not in held for i in early))
            capacity += max(min(k,by_type[True,True])+min(good-k,by_type[False,True])
                            for k in range(low,high+1))
        initial,final = [Counter(plan[i]%f.K for i in optional-held) for plan in (old,new)]
        groups = {new[i]%f.K for i in optional}
        case.assertTrue(subset<=groups)
        case.assertEqual(len(final),len(groups)-len(subset)+capacity)
        data = [len(groups),len(initial),len(final),sum(final.values()),sum(a!=b for a,b in zip(old,new)),
                len({new[i] for i in held}-{old[i] for i in held}),reserve,
                initial[244],initial[246],final[244],final[246],capacity]
        case.assertEqual(data,[int(record[k]) for k in f.FIELDS[1:-1]])
        print(gate,"coverage",len(final),"cut",len(subset),capacity)


if __name__=="__main__":
    if len(sys.argv)==3 and all(Path(p).is_dir() for p in sys.argv[1:]):
        verify(*map(Path,sys.argv[1:]))
    else:
        unittest.main()
