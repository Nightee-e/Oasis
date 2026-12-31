"""Necessary response bounds inferred from direct spacing pushes, even with missing inputs."""
from collections import Counter
from pathlib import Path
import sys

import nested_pairs
from switch_calendar import T, check, read_pair

TICK = 13888*1_000_000
NS = 13888*9
WIDTH = 596*1_000_000
STEP = -(-WIDTH//NS)


def slack(paid,next_paid):
    return (next_paid-WIDTH)//NS - (-(-paid//NS))


def schedule(src,dst,gate):
    _,old,_,new = read_pair(src,dst,gate+"-rotated")
    carry = list(map(int,(dst/"carry.txt").read_text().split()))
    check((src/"carry.txt").read_bytes()==(dst/"carry.txt").read_bytes(),"carry")
    check(old.keys()<=new.keys(),"mandatory set")
    jobs = []
    for key,(tick,k) in new.items():
        n,g = key
        opt = key not in old
        check(opt==(tick-n>=54),"slot type")
        paid = (tick+100)*TICK+carry[tick%T]*1_000_000+(k+1)*WIDTH
        for second in range(4):
            jobs.append((paid+second*T*TICK,opt,g,n//100,tick%T,k))
    jobs.sort()
    next_paid = None
    blocked = Counter()
    for paid,opt,g,j,t,k in reversed(jobs):
        if not opt:
            next_paid = paid
        elif next_paid is not None:
            room = slack(paid,next_paid)
            if room<0:
                blocked[g] += 1
            if g in (244,246) and paid<(T+100)*TICK:
                print("group gen tick sub slack_ns",g,j,t,k,room)
    print(gate,"forbidden even at first ns",sum(blocked.values()),"of which 244/246",blocked[244],blocked[246])
    return [(-(-p//NS),(p+TICK-1)//NS,o) for p,o,*_ in jobs]


def upper(rows,step,delay):
    # hi is nondecreasing. If the current release is omitted, its upper
    # bound still covers the last actual release. Never assume a packet arrived.
    last = option = -step
    worst = 0
    for lo,hi,opt in rows:
        last = min(hi,max(lo,last+step)+delay)
        if opt:
            option = last
        else:
            worst = max(worst,option+step-lo)
    return worst


def analyze(src,dst,paths):
    runs = [nested_pairs.audit(nested_pairs.read(path)) for path in paths]
    for prep,gate in enumerate(("original","early")):
        rows = schedule(src,dst,gate)
        cache = {}
        def bound(d):
            if d not in cache:
                cache[d] = upper(rows,STEP,d)
            return cache[d]
        print(gate,"direct push upper at 192 ns",bound(192))
        for path,pairs in zip(paths,runs):
            span = [pairs[t,prep][0]["max_ns"] for t in range(6)]
            print(path,"min/max observed",min(span),max(span),"above bound",sum(v>bound(192) for v in span))
            for target in (min(span),max(span)):
                low,high = -1,111112
                check(bound(high)>=target,"observation exceeds gate")
                while high-low>1:
                    mid = (low+high)//2
                    if bound(mid)<target:
                        low = mid
                    else:
                        high = mid
                print("peak, necessary delay, upper before, upper at",target,high,
                      bound(low) if low>=0 else None,bound(high))


if __name__=="__main__":
    analyze(Path(sys.argv[1]),Path(sys.argv[2]),list(map(Path,sys.argv[3:])))
