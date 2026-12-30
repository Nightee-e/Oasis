"""Price the fixed 645 reservations in byte times. No physical wire timings."""
from bisect import bisect_left, bisect_right
from collections import deque
import csv
from heapq import heapify, heappush, heappop
from itertools import accumulate
from pathlib import Path
from runpy import run_path
import sys

s = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/shared_schedule.py"))
T,K,N,check = (s[k] for k in ("T","K","N","check"))
B = 13888


def window(starts, release, deadline, fee):
    lo = bisect_left(starts, release)
    return lo, max(lo, bisect_right(starts, deadline-fee))


def assign(windows, period):
    """Earliest deadline at each occupied position, until the seam repeats."""
    release = [[] for _ in range(period)]
    for i,(lo,hi) in enumerate(windows):
        if hi>lo:
            release[lo%period].append((lo%period+hi-lo,i))
    heap = []
    for _ in range(4):
        old = sorted(heap)
        plan = [-1]*period
        for j,arrivals in enumerate(release):
            for entry in arrivals:
                heappush(heap,entry)
            while heap and heap[0][0]<=j:
                heappop(heap)
            if heap:
                plan[j] = heappop(heap)[1]
        heap = [(d-period,i) for d,i in heap if d>period]
        heapify(heap)
        if old==sorted(heap):
            return plan
    raise ValueError("periodic state not established")


def certify(windows, plan):
    """Cover positions reachable from omitted jobs, then recount without the plan."""
    period = len(plan)
    seen = set()
    for j,i in enumerate(plan):
        if i==-1:
            continue
        check(0<=i<len(windows) and i not in seen,"invalid or repeated job")
        a,b = windows[i]
        check((j-a)%period < b-a,"outside window")
        seen.add(i)
    work = deque(i for i in range(len(windows)) if i not in seen)
    covered = bytearray(period)
    while work:
        a,b = windows[work.popleft()]
        lo = a%period
        hi = lo+b-a
        for start,end in ((lo,min(period,hi)),(0,max(0,hi-period))):
            j = covered.find(b"\0",start,end)
            while j>=0:
                check(plan[j]!=-1,"unused position reachable")
                covered[j] = 1
                work.append(plan[j])
                j = covered.find(b"\0",j+1,end)
    # Jobs with no opportunity are forced into any cut, including an empty one.
    prefix = list(accumulate(covered*2,initial=0))
    forced = sum(prefix[a%period+b-a]-prefix[a%period]==b-a for a,b in windows)
    capacity = sum(covered)
    check(len(windows)-len(seen)==forced-capacity,"open bound")
    return len(seen),forced,capacity


def solve(peak,stable,gate,write):
    fee,slots,phase,carry = s["p"]["J"]["pattern"](90,3)
    check(fee==596 and sum(slots)==N,"pattern")
    starts = [t*B+carry[t]+k*fee for t,n in enumerate(slots) for k in range(n)]
    check(all(a+fee<=b for a,b in zip(starts,starts[1:]+[T*B])),"overlap")
    starts += [x+T*B for x in starts]
    prefix = gate+"-rotated"
    lag = (peak/(prefix+"-bounds.bin")).read_bytes()
    prep = int(gate=="early")*B
    opened = [(i//K*100+phase[i%K]+d)*B for i,d in enumerate(lag)]
    due = [(i//K*100+phase[i%K]+63)*B for i in range(N)]
    fixed = []
    for root in (peak,stable):
        for name,data in (("slots",slots),("phases",phase),(prefix+"-bounds",lag)):
            check((root/(name+".bin")).read_bytes()==bytes(data),"input mismatch")
        table = (root/(prefix+".bin")).read_bytes()
        ages = s["verify"](table,phase,slots,lag)
        fixed.append([])
        for j,x in enumerate(starts[:N]):
            g = s["at"](table,j)
            if g==s["EMPTY"]:
                continue
            t = x//B
            n = t-(t-phase[g])%100
            i = n//100%90*K+g
            start = x+(T*B if n<0 else 0)
            check(ages[i]==10+t-n,"age")
            fixed[-1].append((i,start-opened[i]+prep,due[i]-start-fee))
    check({x[0] for x in fixed[0]}=={x[0] for x in fixed[1]},"different selections")
    optimum = len(fixed[0])
    check(optimum==(104998 if prep else 105955),"selection size")

    def evaluate(head,tail,report=False):
        # Even with early staging, the original table gate remains binding.
        extra = max(0,head-prep)
        windows = [window(starts,a+extra,b-tail,fee) for a,b in zip(opened,due)]
        plan = assign(windows,N)
        if not report:
            return N-plan.count(-1)
        count,forced,capacity = certify(windows,plan)
        fit = [sum(h>=head and t>=tail for _,h,t in rows) for rows in fixed]
        check(max(fit)<=count<=optimum,"fixed schedule or upper bound")
        write.writerow([gate,head,tail,*fit,count,forced,capacity])
        return count

    check(evaluate(0,0,True)==optimum,"baseline")
    maxima = []
    for side in (1,2):
        def at(value,report=False):
            return evaluate(value,0,report) if side==1 else evaluate(0,value,report)
        limits = [min(row[side] for row in rows) for rows in fixed]
        lo = max(limits)
        hi = (prep if side==1 else 0)+B
        check(lo<hi and at(hi)<optimum,"expected a binding edge")
        while hi-lo>1:
            mid = (lo+hi)//2
            if at(mid)==optimum:
                lo = mid
            else:
                hi = mid
        maxima.append(lo)
        for v in sorted({*limits,*(k+1 for k in limits),lo,hi}-{0}):
            total = at(v,True)
            check((total==optimum)==(v<=lo),"unclosed threshold")
    evaluate(*maxima,report=True)
    for us in (50,100,500,1000):
        evaluate(0,(us*9*B+999)//1000,True)


if __name__=="__main__":
    write = csv.writer(sys.stdout,lineterminator="\n")
    write.writerow("gate head_bytes tail_bytes peak_fit stable_fit optimal forced capacity".split())
    for gate in ("original","early"):
        solve(Path(sys.argv[1]),Path(sys.argv[2]),gate,write)
