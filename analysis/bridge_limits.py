"""Necessary conditions on a single periodic bridge between two stable tables."""
from itertools import accumulate
from pathlib import Path
from runpy import run_path
import sys

sw = run_path(str(Path(__file__).with_name("switch_calendar.py")))
K,T,check = (sw[k] for k in ("K","T","check"))


def needs(old,new,floor):
    """Minimum extra admissions forced by a shortfall at the first seam."""
    prefix = [0,*accumulate(a-b for a,b in zip(old,new))]
    left = list(accumulate(prefix,max))
    right = list(accumulate(reversed(prefix),max))[::-1]
    short = floor-sum(old)
    return [max(0,short-prefix[k]+max(right[k],prefix[-1]+left[k]))
            for k in range(len(old))]


def bounds(old,new,phases):
    diff = [0]*(T+1)
    for g,phase in enumerate(phases):
        a = [(t+phase,g) in old for t in range(0,T,100)]
        b = [(t+phase,g) in new for t in range(0,T,100)]
        d = needs(a,b,79)
        diff[0] += d[0]
        for k in range(90):
            # A sample at exactly the boundary belongs to the next table.
            diff[100*k+phase+1] += d[(k+1)%90]-d[k]
    return list(accumulate(diff))[:T]


def span(changed):
    n = len(changed)
    check(any(changed),"identical schedules")
    result = [0]*n
    end = 2*n
    for t in range(2*n-1,-1,-1):
        if changed[t%n]:
            end = t
        if t<n:
            result[t] = end-t
    return result


def opportunities(slots,lag,nominal):
    # Give each job the entire link, even if this counts a slot many times.
    prefix = list(accumulate(slots*2,initial=0))
    return [int(prefix[n+63]>prefix[n+d]) for n,d in zip(nominal,lag)]


def impossible(gate,old,phase,can_send):
    for g,p in enumerate(phase):
        start = (gate+99-p)//100
        times = [100*((start+j)%90)+p for j in range(90)]
        suffix = [(n,g) in old for n in times]
        room = can_send[g::K]
        room = room[start:]+room[:start]
        left,right = sum(suffix),0
        for k,(u,v) in enumerate(zip(suffix,room),1):
            left -= u
            right += v
            if left+right<79:
                yield (g,k,left,right)
                break


def main(root):
    phase,slots = [(root/(x+".bin")).read_bytes() for x in ("phases","slots")]
    def load(name):
        lag = (root/(name+"-bounds.bin")).read_bytes()
        nominal = [100*j+p for j in range(90) for p in phase]
        table,sent = sw["load"](root,name,phase,slots,lag)
        return table,sent,opportunities(slots,lag,nominal)

    a,x,orig = load("original-rotated")
    b,y,early = load("early-rotated")
    bad = sw["seams"](x,y,T)[-1]
    forward,reverse = bounds(x,y,phase),bounds(y,x,phase)
    room = span([u!=v for u,v in zip(a,b)])
    strict = [i for i,v in enumerate(bad) if not v]
    longest = max(room)
    check(all(not bad[i] for i,h in enumerate(room) if h==longest),"strict seam")
    print("strict",len(strict),"activation",longest)
    print("gate to_early to_original sum max unavailable(group,prefix,old,possible)")
    for i in strict:
        if room[i]==longest:
            u,v = forward[i],reverse[i]
            print(i,u,v,u+v,max(u,v),list(impossible(i,x,phase,early)),
                  list(impossible(i,y,phase,orig)))


if __name__=="__main__":
    main(Path(sys.argv[1]))
