"""Independent checks for the small and replicated stage assignments."""
import csv
from collections import Counter
from itertools import product
from pathlib import Path
from random import Random
import sys
import unittest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from stage_example import observations, report, RULES, POOLS, PER_POOL, REGION_PAIRS, PROFILES, K
from stage_reserve import Offer, Demand, choose


def tiny_oracle(limits,offers,demands,rule):
    # Test only. Enumerate individual jobs and all subsets of the swap,
    # independently of the matrix, including jobs with unequal link charges.
    at={o.name:o for o in offers}
    events={f for o in offers for f in o.triggers}
    candidates=[]
    for d in demands:
        routes=[]
        for p in d.primary:
            if rule=="normal":
                routes.append((p,None))
            else:
                for b in d.backups:
                    if not at[p].triggers & at[b].triggers:
                        routes.append((p,b))
        for i in range(d.maximum):
            candidates.append(routes+([None] if i>=d.minimum else []))

    def fits(paths):
        return all(sum(at[p].cost.get(k,0) for p in paths)<=budget for k,budget in limits.items())

    def safe(chosen):
        if not fits([p for p,_ in chosen]):
            return False
        if rule=="normal":
            return True
        for f in events:
            alternatives=[]
            for p,b in chosen:
                if f not in at[p].triggers:
                    alternatives.append(((p,),))
                elif rule=="barrier":
                    alternatives.append(((b,),))
                elif rule=="staggered":
                    alternatives.append(((p,),(b,)))
                else:
                    alternatives.append(((p,),(b,),(p,b)))
            if any(not fits([item for group in outcome for item in group])
                   for outcome in product(*alternatives)):
                return False
        return True

    best=None
    for layout in product(*candidates):
        chosen=[x for x in layout if x]
        if (best is None or len(chosen)>best) and safe(chosen):
            best=len(chosen)
    return best


def offer(label,trigger,**cost):
    return Offer(label,frozenset(trigger),cost)


class Reserve(unittest.TestCase):
    def test_one_job_overlap(self):
        args=({"up":1},[offer("old","a",up=1),offer("new","b",up=1)],
              [Demand("show",1,("old",),("new",))])
        self.assertEqual([sum(choose(*args,r).values()) for r in RULES],[1,1,1,0])

    def test_swapping_two_bookings_requires_a_barrier(self):
        args=({"up":1,"down":1},
              [offer("a","x",up=1),offer("b","x",down=1),
               offer("c","y",up=1),offer("d","y",down=1)],
              [Demand("one",1,("a",),("d",)),Demand("two",1,("b",),("c",))])
        self.assertEqual([sum(choose(*args,r).values()) for r in RULES],[2,2,1,1])

    def test_correlated_and_mandatory(self):
        caps={"up":100}
        pool=[offer("a","xz",up=1),offer("b","yz",up=1)]
        ask=[Demand("mandatory",1,("a",),("b",),1)]
        self.assertIsNone(choose(caps,pool,ask,"staggered"))
        self.assertEqual(choose(caps,pool,[Demand("opt",1,(),())],"barrier"),{})
        self.assertIsNone(choose(caps,pool,[Demand("must",1,(),(),1)],"normal"))
        with self.assertRaises(ValueError):
            choose({"up":-1},pool,ask,"normal")
        with self.assertRaises(ValueError):
            choose(caps,pool,[Demand("missing",1,("z",),())],"normal")

    def test_tiny_oracle(self):
        rng=Random(417)
        for _ in range(60):
            caps={k:rng.randrange(1,7) for k in ("up","down")}
            pool=[offer(c,rng.choice(("x","y","z","xy")),up=rng.randrange(1,4),
                        down=rng.randrange(1,4)) for c in "abcd"]
            names=lambda:tuple(rng.sample("abcd",rng.randrange(1,4)))
            demands=[Demand(str(i),1,names(),names(),int(rng.random()<.2)) for i in range(3)]
            for rule in RULES:
                sol=choose(caps,pool,demands,rule)
                self.assertEqual(None if sol is None else sum(sol.values()),
                                 tiny_oracle(caps,pool,demands,rule))

    def test_mixed_roles(self):
        from stage_mixed import assignments, mixed, rows
        data=[(p,*r) for p in ("governor-kib","all-kib") for r in rows(p)]
        with (HERE/"stage-mixed.csv").open(encoding="ascii") as f:
            self.assertEqual(list(csv.reader(f))[1:],[list(map(str,r)) for r in data])
        for profile,d,rule,status,t,total,steady,room in data:
            charges=observations(profile)
            price=charges["T"]//K
            plan=mixed(d,rule,charges)
            # An extra T would breach at least one independent trunk bound.
            other=(t+1) if status=="ok" else 0
            load=26*d+price*other
            extra=max((load+4)//5,26*((d+4)//5),price*((other+4)//5))
            self.assertGreater(load+(extra if rule=="overlap" else 0),12750)
            if status!="ok":
                self.assertIsNone(plan)
                continue
            jobs=[]
            for mode,first,n,p,i,risk,b,j in assignments(plan,charges):
                self.assertEqual(len(jobs),first)
                self.assertEqual(risk,p)
                self.assertNotEqual(p,b)
                jobs.extend((mode,(p,i+k),(b,j+k)) for k in range(n))
            self.assertEqual(len(jobs),total)
            self.assertEqual(sum(m=="D" for m,_,_ in jobs),d)
            for failed in map(str,range(5)):
                both=[(m,old) for m,old,_ in jobs]+[(m,new) for m,old,new in jobs if old[0]==failed]
                self.assertEqual(len({pair for _,pair in both}),len(both))
                usage=Counter()
                for m,(p,i) in both:
                    self.assertTrue(0<=i<200)
                    usage[p]+=charges[m]
                self.assertLessEqual(max(usage.values()),3750*K)
                self.assertLessEqual(sum(usage.values()) if rule=="overlap" else steady*K,12750*K)
                self.assertEqual(steady+room,12750)

    def test_every_endpoint(self):
        self.assertEqual(observations("old-kib"),{"pose":23*K,"T":20*K,"D":26*K})
        self.assertEqual(observations("governor-kib"),{"pose":24*K,"T":20*K,"D":26*K})
        self.assertEqual(observations("all-kib"),{"pose":24*K,"T":21*K,"D":26*K})
        self.assertEqual(observations("old-byte"),{"pose":23303,"T":20316,"D":26212})
        self.assertEqual(observations("governor-byte"),{"pose":23564,"T":20474,"D":26212})
        self.assertEqual(observations("all-byte"),{"pose":23564,"T":20484,"D":26212})
        self.assertEqual(REGION_PAIRS*2*POOLS*PER_POOL*8,10_000_000_000)
        rows=[]
        for row,blocks in (entry for profile in PROFILES for entry in report(profile)):
            rows.append(list(map(str,row)))
            profile,case,_,rule,pose,stage,requested,n,missed,total=row
            self.assertEqual((requested-n,REGION_PAIRS*n),(missed,total))
            tasks=[]
            owners=lambda p:str(int(int(p)>=2)) if case=="correlated" else p
            for first,length,p,i,risk,b,j in blocks:
                self.assertEqual(first,len(tasks))
                self.assertEqual(risk,owners(p))
                if rule!="normal":
                    self.assertNotEqual(risk,owners(b))
                for k in range(length):
                    tasks.append(((p,i+k),risk,(b,j+k) if b else None))
            self.assertEqual(len(tasks),n)
            # Enumerate all complete swaps. Also verify arbitrary partial swaps
            # by testing every endpoint in the union and its worst possible
            # pool/trunk loads. The trunk is charged once unless overlapping.
            events={None} if rule=="normal" else {None}|{risk for p,risk,b in tasks}
            for f in events:
                old=[p for p,risk,b in tasks]
                new=[b if risk==f else p for p,risk,b in tasks]
                peak=old+[b for _,risk,b in tasks if risk==f]
                self.assertEqual(len(peak),len(set(peak)))
                for pool,index in peak:
                    self.assertTrue(0<=int(pool)<POOLS and 0<=index<200)
                    self.assertLessEqual(pose+stage,56*K)
                    self.assertNotEqual((case,pool),("no_grant","0"))
                    self.assertNotEqual(case,"all_weak")
                for pool,count in Counter(p for p,_ in peak).items():
                    self.assertLessEqual(count*stage+PER_POOL*pose,
                                         (7750 if case=="narrow_down" else 9750)*K)
                self.assertEqual(len(new),n)
                self.assertTrue(all(owners(p)!=f for p,_ in new))
                self.assertLessEqual((len(peak) if rule=="overlap" else n)*stage,
                                     (42750 if case=="shared" else 48750)*K-POOLS*PER_POOL*pose)
        self.assertEqual(len(rows),288)
        with (HERE/"stage-reserve.csv").open(encoding="ascii") as f:
            self.assertEqual(list(csv.reader(f))[1:],rows)


if __name__=="__main__":
    unittest.main()
