"""Independent periodic two-lane certificate in integer ns, using kept binary tables."""
from bisect import bisect_right
from heapq import heappush, heappop
from pathlib import Path
import csv
import sys

import switch_calendar as s

H = 17777
PERIOD = 10**9
# Per-lane first free slots at the seam. Missing the early anchor costs 17388 ns.
SEAM = [10319928,10337705]
CASES = (("original",942000000,953100582),("early",828666667,832021185))


def tasks(root,gate):
    name = gate+"-rotated"
    phase = (root/"phases.bin").read_bytes()
    slots = (root/"slots.bin").read_bytes()
    carry = list(map(int,(root/"carry.txt").read_text().split()))
    _,positions = s.load(root,name,phase,slots,(root/(name+"-bounds.bin")).read_bytes())
    jobs,required = [],set()
    for c in range(90):
        for g,ph in enumerate(phase):
            n = c*100+ph
            release = ((n+91)*1_000_000+8)//9
            t,k = positions.get((n,g),(n+54,0))
            if t-n<54:
                due = ((t+100)*13888+carry[t%9000]+596*k)*1_000_000//124992
                required.add((release,g))
            else:
                due = (n+154)*1_000_000//9
            jobs.append((release,due,g))
    s.check(len(jobs)==112500 and all(x[0]<=y[0] for x,y in zip(jobs,jobs[1:])),"source order")
    return jobs,required


def upper(jobs,start,end,h):
    count = sum(r>=start and d<=end for r,d,_ in jobs)
    s.check(count>0,"empty interval")
    return count,end-start-((count+1)//2+1)*h


def schedule(jobs,initial,h,anchor):
    free = initial.copy()
    ready,plan = [],[]
    j = 0
    for i,(release,_,_) in enumerate(jobs):
        # Counts determine the next available lane and time. The pending job
        # chosen for that slot may belong to either original group parity.
        lane = i%2
        t = max(free[lane],release)
        if anchor is not None and t<anchor<t+h:
            t = anchor
        s.check(not plan or plan[-1][0]<=t,"slot order")
        while j<len(jobs) and jobs[j][0]<=t:
            r,d,g = jobs[j]
            heappush(ready,(d,r,g))
            j += 1
        d,r,g = heappop(ready)
        plan.append((t,(r,d,g)))
        free[lane] = t+h
    return plan,free


def margin(plan,h):
    return min(d-t-2*h for t,(_,d,_) in plan)


def recovery(pause,h,period,jobs):
    idle = period-jobs*h
    s.check(idle>0,"no spare time for recovery")
    return idle,(pause+idle-1)//idle,(period-pause)//jobs


def waiting(starts,i,due,gap):
    # Packing finished strictly after due. At the previous pack timestamp
    # all planned starts through due-gap have passed, but i has not begun.
    return max(0,bisect_right(starts,due-gap)-i) if i else 0


def verify(root):
    for gate,a,b in CASES:
        jobs,required = tasks(root,gate)
        hard = [x for x in jobs if (x[0],x[2]) in required]
        count,cap = upper(hard,a,b,H)
        plain,_ = schedule(jobs,SEAM,H,None)
        base = margin(plain,H)
        plan,free = schedule(jobs,SEAM,H,a if gate=="early" else None)
        s.check(sorted(jobs)==sorted(job for _,job in plan),"identity")
        s.check(free==[t+PERIOD for t in SEAM],"cycle")
        for lane in (0,1):
            before = free[lane]-PERIOD-H
            for t,(r,d,_) in plan[lane::2]:
                s.check(t>=max(r,before+H) and t+2*H+cap<=d,"two-stage slot")
                before = t
        s.check(cap==margin(plan,H),"upper/lower disagreement")
        yield gate,len(hard),a,b,count,base,cap,cap-base,*recovery(cap,H,PERIOD,len(plan)//2)


if __name__=="__main__":
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(("gate mandatory start_ns end_ns count plain_ns optimal_ns gained_ns "
                  "idle_ns recovery_periods recurrent_h_ns").split())
    out.writerows(verify(Path(sys.argv[1])))
