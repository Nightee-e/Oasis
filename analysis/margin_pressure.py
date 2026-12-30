"""90 Hz. Replay the measured INNER periods, either clipped or with a periodic boundary."""
from bisect import bisect_right
from functools import lru_cache
from itertools import accumulate
from math import gcd
from pathlib import Path
from runpy import run_path
import csv
import sys

HERE = Path(__file__).resolve().parent
margin = run_path(str(HERE/"window_margin.py"))
wire = run_path(str(margin["MAC"]/"wire_pressure.py"))
K,check = wire["K"],wire["check"]
FIELDS = ("trial stride side margin cyclic jobs total_B fluid_miss_B fifo_miss_jobs "
          "fifo_miss_B carry_jobs carry_bytes").split()


def traces():
    return wire["traces"](HERE,"ninety",90,1000000,True)


def costs(data,trial,stride):
    bins = [a[1:-1] for a in data]
    # Rotate interior periods only. Preserve both sides' trial allocation.
    groups = [(bins[trial if trial>=0 else g%4],stride*(g//4)%144) for g in range(K)]
    return [b[(i+d)%144] for i in range(144) for b,d in groups]


@lru_cache(None)
def calendar(extra,cyclic):
    rows = margin["records"]() if extra else margin["low"]["records"]()
    row, = (r for r in rows if r[0]==90)
    if extra:
        margin["verify"](row)
    else:
        margin["adaptive"]["verify"](*row)
    _,price,k,first,samples,slots = row
    check((k,price,first)==(K,596,0),"size")
    # Prepend one generation so both cursors may start with unfinished work.
    ticks = 72000 if cyclic else 14400
    released = list(accumulate(samples*(ticks//100+1),initial=0))
    end = released[-1]
    room = []
    left = end-K
    for t in range(ticks+(0 if cyclic else 63)):
        count = min(left,slots[t%9000])
        left -= count
        # Sample t can use ticks t through t+62 inclusive.
        room.append((released[min(101+t,len(released)-1)],released[101+t-63],count*price))
    check(left==0,"all reservations accounted for")
    return room


def step(room,prefix,head,done):
    """Prefix costs. head counts FIFO jobs, done counts bytes under divisible service."""
    fluid = lost = missed = 0
    for ready,due,capacity in room:
        if done<prefix[due]:
            fluid += prefix[due]-done
            done = prefix[due]
        done = min(prefix[ready],done+capacity)
        if head<due:
            missed += due-head
            lost += prefix[due]-prefix[head]
            head = due
        head = bisect_right(prefix,prefix[head]+capacity,head,ready+1)-1
    return fluid,missed,lost,head,done


def run(charges,extra,cyclic):
    n = 5 if cyclic else 1
    room = calendar(extra,cyclic)
    prefix = list(accumulate(charges[-K:]+charges*n,initial=0))
    jobs,amount = len(prefix)-1,prefix[-1]
    carry = (0,0)
    for _ in range(4):
        j,b = carry
        result = step(room,prefix,K-j,prefix[K]-b)
        carry = jobs-result[3],amount-result[4]
        if not cyclic:
            check(carry==(0,0),"unsettled tail")
        if carry==(j,b):
            check(result[0]<=result[2],"divisible lower bound")
            return *result[:3],*carry
    raise ValueError("cycle has not closed")


def results():
    d = traces()
    cases = [(t,0) for t in range(4)]+[(-1,0)]+[(-1,s) for s in range(144) if gcd(s,144)==1]
    for trial,stride in cases:
        for side in (0,1):
            charges = costs([pair[side] for pair in d],trial,stride)
            for cyclic in (0,1):
                factor = 5 if cyclic else 1
                for extra in (0,4):
                    yield (trial,stride,side,extra,cyclic,len(charges)*factor,sum(charges)*factor,
                           *run(charges,extra,cyclic))


if __name__=="__main__":
    if sys.argv[1:]==["--generate"]:
        out = csv.writer(sys.stdout,lineterminator="\n")
        out.writerow(FIELDS)
        out.writerows(results())
    else:
        data = wire["p"]["f"]["rows"](HERE/"margin-pressure.csv")
        check(len(data)==424 and all(list(r)==FIELDS for r in data),"coverage")
        for cyclic in (0,1):
            for extra in (0,4):
                for name in ("sync","mixed","shift"):
                    rows = [r for r in data if (r["cyclic"],r["margin"])==(cyclic,extra) and
                            ("sync" if r["trial"]>=0 else "shift" if r["stride"] else "mixed")==name]
                    print(cyclic,extra,name,[sum(r[k] for r in rows) for k in FIELDS[7:]],
                          "failed cases",len({(r["trial"],r["stride"]) for r in rows if r["fifo_miss_jobs"]}))
