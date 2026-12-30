"""Apply measured per-period egress charges to synthetic cohorts, preserving the two sides.

A period total is a stress input. It is not an identified datagram or an observed
job release. Scenarios reuse traces. No endpoint population or distribution is inferred.
"""
from collections import deque
from functools import lru_cache
from pathlib import Path
from runpy import run_path
import csv
import json
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent/"analysis"
p = run_path(str(HERE/"peak_replay.py"))
check,K = p["check"],p["K"]
SETS = [("fast",60,1000000),("limited",60,128000),("ninety",90,1000000)]


def traces(root,name,hz,limit,stream):
    source = root/f"stream-{name}.jsonl"
    records = [json.loads(line) for line in source.read_text().splitlines()]
    visible = [r for r in records if r["case"]==1 and r["stream"]==stream]
    check([r["trial"] for r in visible]==list(range(4)),"trials")
    for r in visible:
        check((r["limit"],r["hz"],r["width"])==(limit,hz,50),"source")
        for side,meters in enumerate((r["meter"][:1],r["meter"][1:])):
            bins = r["wire"]["bins"][side]
            check(len(bins)==hz*8//5+2 and all(type(x) is int and x>=0 for x in bins),"bins")
            check(sum(bins)==sum(n*c for n,c in r["wire"]["sizes"][side])
                  ==sum(m[0] for m in meters),"byte conservation")
    return [r["wire"]["bins"] for r in visible]


@lru_cache(None)
def layout(hz,plan):
    # Retain only opportunities assigned to the measured number of generations,
    # including their last few services after the trace-end boundary.
    price,slots,phases,_ = p["pattern"](hz,plan)
    n = hz*8//5
    window = 7*(hz//10)
    left = n*K
    available = []
    for t in range(n*100+window):
        count = min(left,slots[t%len(slots)])
        available.append(count)
        left -= count
    check(left==0,"missing tail")
    return price,available,phases,window


def fluid(arrivals,capacity,window):
    """Count unserved bytes with divisible work and common relative deadlines."""
    check(len(arrivals)==len(capacity) and window>=1,"period")
    outstanding = deque()
    miss = 0
    for i,(need,room) in enumerate(zip(arrivals,capacity)):
        while outstanding and outstanding[0][0]<=i:
            miss += outstanding.popleft()[1]
        if need:
            outstanding.append([i+window,need])
        while room and outstanding:
            front = outstanding[0]
            take = min(front[1],room)
            room -= take
            front[1] -= take
            if not front[1]:
                outstanding.popleft()
    return miss+sum(x for _,x in outstanding)


def intact(ordered,phases,slots,price,window):
    """FIFO in nominal order. At equal relative deadlines it is EDF with fixed ties.
    A period's entire charge must fit one tick. Failure of this greedy rule is not a bound.
    """
    sent = missed = late = at = 0
    for tick,units in enumerate(slots):
        room = units*price
        while at<len(ordered):
            cycle,g = divmod(at,len(phases))
            release = 100*cycle+phases[g]
            if release>tick:
                break
            cost = ordered[at]
            if tick>=release+window:
                missed += 1
                late += cost
            elif cost>room:
                break
            else:
                room -= cost
                sent += cost
            at += 1
    missed += len(ordered)-at
    late += sum(ordered[at:])
    check(sent+late==sum(ordered),"intact charge")
    return missed,late


def scenario(sides,hz,plan,how,trial,stride=37):
    price,slots,phases,window = layout(hz,plan)
    n = hz*8//5
    bins = [r[1:-1] for r in sides]
    check(len(bins)==4 and all(len(r)==n for r in bins),"directions")
    if how=="sync":
        use = [trial]*K
    else:
        check(how in ("mixed","shift") and trial==-1,"mixing")
        use = [g%4 for g in range(K)]
    # Rotate only the measured inner series for a synthetic desynchronised control.
    offsets = [stride*(g//4)%n if how=="shift" else 0 for g in range(K)]
    head = sum(sides[j][0] for j in use)
    tail = sum(sides[j][-1] for j in use)
    demand = [0]*len(slots)
    bad = [0]*K
    excess = 0
    job = 0
    ordered = []
    pooled = peak = over_ticks = 0
    for tick,count in enumerate(slots):
        amount = 0
        for _ in range(count):
            generation,g = divmod(job,K)
            r = bins[use[g]][(generation+offsets[g])%n]
            demand[generation*100+phases[g]] += r
            if r>price:
                bad[g] += 1
                excess += r-price
            ordered.append(r)
            amount += r
            job += 1
        delta = max(0,amount-price*count)
        over_ticks += int(delta>0)
        peak = max(peak,delta)
        pooled += delta
    total = sum(demand)
    check(total==sum(sum(bins[j]) for j in use),"charge changed")
    shortage = fluid(demand,[s*price for s in slots],window)
    check(max(0,total-price*job)<=shortage<=pooled<=excess,"relaxation order")
    greedy,miss_B = intact(ordered,phases,slots,price,window)
    check(shortage<=miss_B,"divisible lower bound")
    return (price,job,head,tail,total,sum(bad),max(bad),excess,over_ticks,peak,pooled,shortage,greedy,miss_B)


FIELDS = ("source stream plan side method trial price jobs before_B after_B inner_B over_jobs "
          "worst_group over_B over_ticks max_tick_B pooled_over_B fluid_miss_B fifo_miss_jobs fifo_miss_B").split()


def rows(root):
    for name,hz,limit in SETS:
        for stream in (False,True):
            data = traces(root,name,hz,limit,stream)
            for plan in (1,2):
                for side in (0,1):
                    for how,trial in [("sync",t) for t in range(4)]+[("mixed",-1),("shift",-1)]:
                        z = scenario([r[side] for r in data],hz,plan,how,trial)
                        yield name,int(stream),plan,side,how,trial,*z


def summarize(path):
    with path.open(encoding="ascii",newline="") as f:
        data = list(csv.DictReader(f))
    for name,hz,_ in SETS:
        for stream in (0,1):
            for plan in (1,2):
                section = [r for r in data if (r["source"],int(r["stream"]),int(r["plan"]))
                           ==(name,stream,plan)]
                print(name,stream,plan,end=" ")
                for method in ("sync","mixed","shift"):
                    group = [r for r in section if r["method"]==method]
                    check(len(group)==(8 if method=="sync" else 2),"incomplete")
                    print(method,[sum(int(r[k]) for r in group) for k in
                        ("jobs","over_jobs","over_B","pooled_over_B","fluid_miss_B","fifo_miss_jobs","fifo_miss_B")],end=" ")
                print()


def sweep(root,plan=2):
    from math import gcd
    data = traces(root,"ninety",90,1000000,True)
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(["stride","side",*FIELDS[6:]])
    for stride in range(1,144):
        if gcd(stride,144)!=1:
            continue
        for side in (0,1):
            result = scenario([r[side] for r in data],90,plan,"shift",-1,stride)
            out.writerow((stride,side,*result))


if __name__=="__main__":
    if sys.argv[1:2]==["--sweep"]:
        sweep(ROOT if len(sys.argv)==2 else Path(sys.argv[2]))
    elif sys.argv[1:]==["--summary"]:
        summarize(HERE/"wire-pressure.csv")
    else:
        root = ROOT if len(sys.argv)==1 else Path(sys.argv[1])
        out = csv.writer(sys.stdout,lineterminator="\n")
        out.writerow(FIELDS)
        out.writerows(rows(root))
