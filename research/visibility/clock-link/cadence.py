"""Latest cyclic captures at fixed network reservations. All shifts in whole ns."""
from pathlib import Path
import csv
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from common_35 import build, construct, key, report
from uniform_clock import ACTION, BYTE, MS, G, require

N = 90
LIMIT = 6_000_000


def latest(ceiling, rate):
    """Greatest minorant with bounded change, including last-to-first."""
    if not ceiling or rate < 0 or min(ceiling) < 0:
        raise ValueError("invalid constraints")
    n = len(ceiling)
    a = list(ceiling)*3
    for i in range(1,3*n):
        a[i] = min(a[i],a[i-1]+rate)
    for i in reversed(range(3*n-1)):
        a[i] = min(a[i],a[i+1]+rate)
    return a[n:2*n]


def limits(plans):
    cap = [[LIMIT]*N for _ in range(G)]
    union = set()
    for rows in plans:
        for r in rows:
            if r[1]!="pose":
                continue
            start,_,g,_,_,at,_ = r
            c = key(r)
            require(0<=c<N,"cycle")
            cap[g][c] = min(cap[g][c],(start-at-MS)//9)
            union.add((g,c,start-at))
    return cap,sorted(union)


def one(cap,actions,rate):
    shifts = [latest(row,rate) for row in cap]
    for y,row in zip(shifts,cap):
        require(all(0<=v<=r and abs(v-y[j-1])<=rate for j,(v,r) in enumerate(zip(y,row))),"cadence")
    tail = [8*MS - ACTION*BYTE - gap + 9*shifts[g][c] for g,c,gap in actions]
    require(max(tail)<=7*MS-ACTION*BYTE,"one ms readiness")
    return shifts,(min(tail)//9,sum(v<4*MS for v in tail),sum(v<6*MS for v in tail))


def fixture(plans,shifts):
    yield ("hz","group","cycle","sample_ns","start_ns","shift_ns")
    for hz,g,rows in ((35,754,plans[2]),(45,754,plans[1]),(80,0,plans[0])):
        picked = [r for r in rows if r[1]=="pose" and r[2]==g]
        require(len(picked)==hz and len({key(r) for r in picked})==hz,"fixture")
        for r in sorted(picked,key=key):
            c = key(r)
            yield hz,g,c,r[5]//9,r[0]//9,shifts[g][c]


def prepare():
    plan,phase = build(1)
    plans = construct(plan,phase)
    list(report(plans,phase))
    cap,actions = limits(plans)
    return plans,cap,actions


if __name__=="__main__":
    plans,cap,actions = prepare()
    out = csv.writer(sys.stdout,lineterminator="\n")
    if len(sys.argv)==2:
        shifts,_ = one(cap,actions,int(sys.argv[1]))
        out.writerows(fixture(plans,shifts))
    else:
        out.writerow(("max_step_ns","reservations","min_tail_ns","under_4ms","under_6ms"))
        for rate in (0,500000,1000000,1500000,2000000,2500000,3000000,3500000,4000000,4500000,5000000,5500000,6000000):
            _,stats = one(cap,actions,rate)
            out.writerow((rate,len(actions),*stats))
