"""Preserve a prescribed number of D appointments in the shared example."""
from pathlib import Path
import csv
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from stage_reserve import Booking, Offer, Demand, choose, require
from stage_example import observations, fixture, template, POOLS, PER_POOL, K

TARGETS=(0,1,25,50,100,200,300,400,408,409,490,491)


def mixed(count,rule,charges):
    require(type(count) is int and 0<=count<=POOLS*PER_POOL,"required count")
    require(rule in ("staggered","overlap"),"mixed rule")
    limits = None
    offers,requests = [],[]
    for mode in ("D","T"):
        caps,group,_ = fixture("shared",mode,charges)
        require(limits is None or limits==caps,"different shared limits")
        limits=caps
        names=tuple(mode+o.name for o in group)
        offers.extend(Offer(mode+o.name,o.triggers,o.cost) for o in group)
        lo,hi = (count,count) if mode=="D" else (0,max(0,POOLS*PER_POOL-count))
        requests.append(Demand(mode,hi,names,names,lo))
    return choose(limits,offers,requests,rule)


def assignments(sol,charges):
    # T and D share physical endpoint indices. Never start both at offset zero.
    stripped={Booking(x.demand,x.primary[1:],x.backup[1:]):n for x,n in sol.items()}
    _,pools,_=fixture("shared","T",charges)
    for x,block in zip(sorted(stripped),template(stripped,pools)):
        yield (x.demand,*block)


def rows(profile):
    charges=observations(profile)
    for d in TARGETS:
        for rule in ("staggered","overlap"):
            sol=mixed(d,rule,charges)
            if sol is None:
                yield d,rule,"infeasible","","","",""
                continue
            require(d==sum(n for x,n in sol.items() if x.demand=="D"),"lost a mandatory D")
            t=sum(sol.values())-d
            usage=[0]*POOLS
            for x,n in sol.items():
                usage[int(x.primary[1:])]+=charges[x.demand]*n
            # Different equivalent solutions can use different spare slots.
            room = 42750*K-POOLS*PER_POOL*charges["pose"]-sum(usage)
            require(room>=(max(usage) if rule=="overlap" else 0),"handoff")
            yield d,rule,"ok",t,d+t,sum(usage)//K,room//K


if __name__=="__main__":
    out=csv.writer(sys.stdout,lineterminator="\n")
    if len(sys.argv)==4 and sys.argv[1]=="--blocks" and sys.argv[3] in ("staggered","overlap"):
        costs=observations("all-kib")
        result=mixed(int(sys.argv[2]),sys.argv[3],costs)
        if result is None:
            raise SystemExit("infeasible required count")
        out.writerow(("service","first","count","pool","offset","risk","backup","spare"))
        out.writerows(assignments(result,costs))
    elif len(sys.argv)==1:
        out.writerow(("profile","required_D","rule","result","maximum_T","total","steady_KiBps","remaining_KiBps"))
        for profile in ("governor-kib","all-kib"):
            out.writerows((profile,*r) for r in rows(profile))
    else:
        raise SystemExit("use --blocks N staggered|overlap or no arguments")
