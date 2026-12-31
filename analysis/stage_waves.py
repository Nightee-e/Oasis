"""Planned make-before-break on a common link. No socket or clock access."""
import csv
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from stage_reserve import Demand, Offer, choose, require
from stage_example import K, PER_POOL, POOLS, observations, fixture

D = 100
TICKS = (1,2,3,4,5,8,10,16,20,32,40,64,100,116,117,128)


def fixed_peer(mode,rate,charges):
    """A <-> C becomes B <-> C. Return the two decisions and a burst bound."""
    q=charges[mode]
    f=charges["pose"]
    caps={f"{side}.{way}":(rate if side=="C" else 56)*K-f
          for side in "ABC" for way in ("up","down")}
    candidates=[Offer(s,frozenset((s,)),{r:q for r in caps if r[0] in (s,"C")})
                for s in "AB"]
    job=[Demand(mode,1,("A",),("B",),1)]
    can=[int(choose(caps,candidates,job,rule) is not None) for rule in ("staggered","overlap")]
    excess=f+2*q-rate*K
    # Conditional on exactly sustained quoted demand, not a latency guarantee.
    burst=2048
    return (mode,rate,*can,f+q,f+2*q,max(0,excess-burst),
            (burst*1_000_000_000)//excess if excess>0 else "")


def slots(t,d,steps,room,a,b,*,materialize=False):
    """For each count of D, a pattern admits up to the residual number of T.
    Let HiGHS choose how many of each pattern. Reduce variation in the D count.
    """
    import numpy as np
    from scipy.optimize import Bounds,LinearConstraint,milp

    if room<0:
        return None
    bins=POOLS*steps
    ys=np.arange(1+min(d,room//b))
    xs=(room-b*ys)//a
    rows=np.array([np.ones(len(ys)),ys,xs])
    result=milp((ys-d/bins)**2,integrality=1,bounds=Bounds(0,bins),
                constraints=LinearConstraint(rows,[bins,d,t],[bins,d,np.inf]),
                options={"mip_rel_gap":0})
    if result.status==2:
        return None
    if not result.success:
        raise RuntimeError(result.message)
    chosen=[]
    for x,y,n in zip(xs,ys,result.x):
        require(abs(n-round(n))<1e-6 and n>=-1e-6,"pattern")
        chosen.extend([(int(x),int(y))]*round(n))
    require(len(chosen)==bins and sum(y for x,y in chosen)==d,"pattern counts")
    extra=sum(x for x,y in chosen)-t
    require(extra>=0,"insufficient slots")
    if not materialize:
        return True
    # Slots can omit optional T jobs. No required D may be removed.
    order=lambda v:a*v[0]+b*v[1]
    for _ in range(extra):
        i=max((i for i,(x,_) in enumerate(chosen) if x),key=lambda i:order(chosen[i]))
        x,y=chosen[i]
        chosen[i]=x-1,y
    return sorted(chosen,key=order,reverse=True)


def rejection(t,d,steps,room,a,b):
    """Integer certificate that t T jobs cannot fit. We only need four cuts."""
    if room<0:
        return "steady"
    for wt,wd,label in ((a,b,"bytes"),(1,0,"T"),(0,1,"D"),(1,1,"jobs")):
        possible=max(wt*((room-b*y)//a)+wd*y for y in range(min(d,room//b)+1))
        if wt*t+wd*d>possible*POOLS*steps:
            return label
    raise ValueError("no independent upper bound")


def assign(pattern,d,t,steps,room,a,b,local,eligible):
    """Materialize the template for one paired region. Only one pool retires."""
    tasks=[]
    for old in range(POOLS):
        group=[]
        for pulse,(nt,nd) in enumerate(pattern[old::POOLS]):
            require(pulse<steps and a*nt+b*nd<=room,"trunk overlap")
            group.extend((pulse,service) for service in "D"*nd+"T"*nt)
        tasks.append(group)
    require(sum(len(g) for g in tasks)==t+d,"assignment")
    require(sum(s=="D" for g in tasks for _,s in g)==d,"required")
    cost={"T":a,"D":b}
    active=[sum(cost[s] for _,s in g) for g in tasks]
    require(all(n<=local for n in active) and all(len(g)<=eligible for g in tasks),"primary")
    rows=[]
    for old,g in enumerate(tasks):
        load=active.copy()
        for i,(pulse,service) in enumerate(g):
            # Each of the four surviving pools takes every fourth task.
            new=(old+1+i%(POOLS-1))%POOLS
            spare=len(tasks[new])+i//(POOLS-1)
            load[new]+=cost[service]
            require(spare<eligible and load[new]<=local,"surviving pool")
            rows.append((len(rows),service,old,i,new,spare,pulse))
    return rows


def waves(steps,charges):
    require(type(steps) is int and 1<=steps<=128,"wave count")
    a,b=charges["T"],charges["D"]
    limits,_,_=fixture("shared","T",charges)
    trunk=limits["left.up"]
    local=limits["left.0.up"]
    eligible=limits["left.0.consent"]
    lo,hi=0,min((trunk-b*D)//a,POOLS*PER_POOL-D)+1
    while lo+1<hi:
        mid=(lo+hi)//2
        if slots(mid,D,steps,trunk-a*mid-b*D,a,b) is None:
            hi=mid
        else:
            lo=mid
    room=trunk-a*lo-b*D
    pattern=slots(lo,D,steps,room,a,b,materialize=True)
    require(pattern is not None,"mandatory services")
    proof=rejection(lo+1,D,steps,room-a,a,b)
    rows=assign(pattern,D,lo,steps,room,a,b,local,eligible)
    return (steps,D,lo,D+lo,room//K,proof),rows


if __name__=="__main__":
    charges=observations("all-kib")
    out=csv.writer(sys.stdout,lineterminator="\n")
    if sys.argv[1:]==["--peer"]:
        out.writerow(("service","C_KiBps","exclusive","overlap","normal_Bps","two_Bps",
                      "excess_after_1s_B","burst_ns"))
        for price in (56,68,80):
            for service in ("T","D"):
                out.writerow(fixed_peer(service,price,charges))
    elif len(sys.argv)==3 and sys.argv[1]=="--seats":
        out.writerow(("job","mode","old_pool","old_slot","new_pool","new_slot","wave"))
        out.writerows(waves(int(sys.argv[2]),charges)[1])
    elif not sys.argv[1:]:
        out.writerow(("waves","D","max_T","total","room_KiBps","exclusion"))
        for w in TICKS:
            out.writerow(waves(w,charges)[0])
    else:
        raise SystemExit("use --peer or --seats N or no arguments")
