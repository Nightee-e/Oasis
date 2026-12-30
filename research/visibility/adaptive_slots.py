"""T64 J=1. Exact extremes for a selectable, repeated 100-tick sampling pattern.

Synthesis uses the Windows difference-constraint solver and may add slack.
The positive verifier and the capacity witnesses do not use that solver.
"""
import csv
import sys
from itertools import accumulate
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parent
elastic = run_path(str(ROOT/"elastic_slots.py"))
m = elastic["m"]
win,check,BLOCK = m["win"],m["check"],m["BLOCK"]
CASES = [(60,811,1382),(60,897,1250),(90,811,919),(90,596,1250)]
FIELDS = "hz,size,k,first,samples_hex,slots_hex".split(",")


def cuts(hz,size):
    """Maximum packet count across 8 or 20 periods, using even tails only."""
    check(hz in (60,90) and type(size) is int and size>0,"setting")
    h,tails,_ = m["streams"](hz)
    b = 1250000//hz
    windows = [(5532,6366)] if hz==60 else [(3978,5229),(8658,9549)]
    cap = sum((b-h[i])//size for i in range(5525,5532)) if hz==60 else 0
    details = []
    for left,right in windows:
        work = sum((h+h)[left:right])
        for r,d,n in tails[0]:
            release = left+(r-left)%len(h)
            if release+d<=right:
                work += n*BLOCK
        packets = ((right-left)*b-work)//size
        cap += packets
        details.append((work,packets))
    return cap,8 if hz==60 else 20,details


def residual(high,slots,budget,size):
    """Carry into a tick only if the next tick can pay it after all firm reservations."""
    free = [budget-v-size*n for v,n in zip(high,slots)]
    check(len(slots)==len(high) and min(free)>=0,"overfull tick")
    starts,crosses = [],[]
    owed = idle = 0
    for i,f in enumerate(free):
        check(owed<=f,"carry")
        full,rem = divmod(f-owed,BLOCK)
        cross = bool(rem and i+1<len(free) and free[i+1]>=BLOCK-rem)
        starts.append(full+int(cross))
        crosses.append(cross)
        if not cross:
            idle += rem
        owed = BLOCK-rem if cross else 0
    check(not owed and sum(starts)*BLOCK+idle==sum(free),"total")
    return starts,crosses,idle


def verify(hz,size,k,first,samples,slots):
    """Direct cyclic check. Each occurrence retains its own paired colour and deadline."""
    period = hz*100
    check(hz in (60,90) and size>0 and k>0 and type(first) is int,"header")
    check(len(samples)==100 and sum(samples)==k,"samples")
    check(len(slots)==period and sum(slots)==k*hz,"slots")
    check(all(type(x) is int and x>=0 for x in samples+slots),"negative")
    phases = [j for j,n in enumerate(samples) for _ in range(n)]
    counts = [0]*k
    ordinal = first
    window = 7*(hz//10)
    high,tails,_ = m["streams"](hz)
    starts,crosses,idle = residual(high,slots,1250000//hz,size)
    for i,n in enumerate(slots):
        for _ in range(n):
            cycle,colour = divmod(ordinal,k)
            release = 100*cycle+phases[colour]
            check(release<=i and i+1<=release+window,"sample deadline")
            counts[colour] += 1
            ordinal += 1
    check(counts==[hz]*k,"colour recurrence")
    even,odd = [m["replay"](starts,crosses,jobs) for jobs in tails]
    return max(samples),max(slots),idle,*even,*odd


def generate(hz,size,k,peak=None,margin=0):
    h,tails,_ = m["streams"](hz)
    period = 100*hz
    b = 1250000//hz
    window = 7*(hz//10)
    # For 897 B the repeated bottleneck can need 23 whole services in one tick.
    edges = []
    for i,v in enumerate(h):
        reserve = 0 if size==897 and 5<=i%120<=11 else BLOCK-1
        if margin and size==897:
            # Restrict the 23-slot search to six short spans to avoid fragmenting tails.
            wide = any(t-7<=i<=t for t in (372,612,2652,3492,5532,5772))
            reserve = 0 if wide else BLOCK-1
        edges.append((i,1,(b-v-reserve)//size))
    intervals = []
    for _,i,n,fixed in elastic["pressure"]((h,tails)):
        cap = (b*n-fixed-(1 if margin else 3)*BLOCK)//size
        if cap<k*((n+window-2+100)//100):
            intervals.append((i,n,fixed))
            edges.append((i,n,cap))
    for attempt in range(2):
        solution = win["solve"](period,edges,window,k,k if peak is None else peak,margin)
        check(solution is not None,"synthesis failed")
        x,y = solution
        nums = [b-a for a,b in zip(x,x[1:]+[x[0]+hz*k])]
        samples = [b-a for a,b in zip(y,y[1:]+[k])]
        starts,crosses,_ = residual(h,nums,b,size)
        prefix = list(accumulate(starts*2,initial=0))
        head = list(accumulate(h*2,initial=0))
        again = False
        for j,(i,n,fixed) in enumerate(intervals):
            complete = prefix[i+n]-prefix[i]-int(crosses[(i+n-1)%period])
            missing = fixed-(head[i+n]-head[i])-complete*BLOCK
            if missing>0:
                # A search heuristic, not a necessary condition for other solutions.
                edges[period+j] = (i,n,edges[period+j][2]-(missing+size-1)//size)
                again = True
        if not again:
            record = hz,size,k,x[0],samples,nums
            verify(*record)
            return record
    raise ValueError("unsatisfied interval")


def records(hz):
    with (ROOT/f"adaptive-{hz}.csv").open(encoding="ascii",newline="") as f:
        reader = csv.DictReader(f)
        check(reader.fieldnames==FIELDS,"fields")
        for r in reader:
            yield (*(int(r[key]) for key in FIELDS[:4]),
                   *(list(bytes.fromhex(r[key])) for key in FIELDS[4:]))


if __name__=="__main__":
    if sys.argv[1:]:
        hz = int(sys.argv[1])
        check(hz in (60,90),"Hz")
        output = csv.writer(sys.stdout,lineterminator="\n")
        output.writerow(FIELDS)
        for setting in CASES:
            if setting[0]==hz:
                row = generate(*setting)
                output.writerow([*row[:4],*(bytes(z).hex() for z in row[4:])])
    else:
        data = [r for hz in (60,90) for r in records(hz)]
        check([r[:3] for r in data]==CASES,"cases")
        print("hz,size,k,peak_samples,peak_services,idle_tail_B,even,even_split,odd,odd_split,"
              "rejected_size,rejected_k,cycles,capacity,demand")
        for row in data:
            hz,size,k = row[:3]
            test_size = size+int(k==1250)
            test_k = k+int(k!=1250)
            cap,cycles,_ = cuts(hz,test_size)
            check(cap<cycles*test_k,"upper bound")
            print(hz,size,k,*verify(*row),test_size,test_k,cycles,cap,cycles*test_k,sep=",")
