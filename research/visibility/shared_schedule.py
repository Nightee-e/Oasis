"""Construct and verify deterministic one-second schedules under release bounds.

The schedule is independent of individual device identifiers. Publication and
permission checks for an actual deployment are outside this offline experiment.
"""
import csv
from heapq import heappop, heappush, heapify
from pathlib import Path
from runpy import run_path
import sys

HERE = Path(__file__).resolve().parent
p = run_path(str(HERE/"destination_check.py"))
K,T,N,check = (p[k] for k in ("K","T","N","check"))
EMPTY = (1<<11)-1
FIELDS = "input bound max_lag jobs assigned miss worst run empty stale peak gap rounds".split()
CUTS = "input bound start length forced slots miss".split()


def bounds(lags):
    check(len(lags)==4 and all(len(x)==N and max(x)<63 for x in lags),"input")
    latest = bytes(map(max,zip(*lags)))
    by_group = bytes(max(latest[g::K]) for g in range(K))*90
    yield "aligned",latest
    yield "rotated",by_group
    yield "uniform",bytes([max(latest)])*N


def build(phase,slots,delay):
    ready = [[] for _ in range(T)]
    for i,lag in enumerate(delay):
        j,g = divmod(i,K)
        a = (j*100+phase[g]+lag)%T
        ready[a].append((lag,g))
    heap = []
    for turn in range(8):
        old = sorted(heap)
        plan = []
        for t,n in enumerate(slots):
            for lag,g in ready[t]:
                if turn or t>=lag:
                    heappush(heap,(t-lag,g))
            while heap and heap[0][0]+63<=t:
                heappop(heap)
            for _ in range(n):
                plan.append(heappop(heap)[1] if heap else EMPTY)
        # Normalize the next period's pending stamps before comparing states.
        heap = [(r-T,g) for r,g in heap if r+63>T]
        heapify(heap)
        if turn and old==sorted(heap):
            return plan,turn+1
    raise ValueError("calendar did not repeat")


def pack(plan):
    check(len(plan)==N,"length")
    out = bytearray()
    word = used = 0
    for g in plan:
        check(0<=g<K or g==EMPTY,"group")
        word |= g<<used
        used += 11
        while used>=8:
            out.append(word&255)
            word >>= 8
            used -= 8
    if used:
        out.append(word)
    return bytes(out)


def at(data,i):
    check(0<=i<N,"index")
    a,shift = divmod(11*i,8)
    return (int.from_bytes(data[a:a+3],"little")>>shift)&EMPTY


def verify(data,phase,slots,delay):
    check(len(data)==(11*N+7)//8 and data[-1]<16,"size or padding")
    age = bytearray(N)
    pos = 0
    for t,capacity in enumerate(slots):
        for _ in range(capacity):
            g = at(data,pos)
            pos += 1
            if g==EMPTY:
                continue
            check(g<K,"unknown group")
            wait = (t-phase[g])%100
            i = ((t-wait)//100%90)*K+g
            check(delay[i]<=wait<=62 and not age[i],"duplicate or unavailable")
            age[i] = 10+wait
    check(pos==N,"calendar")
    return age


def audit(age):
    stats = p["summary"]([age])
    stats[1] = N-stats[0]
    return stats


def build_all(root):
    root.mkdir()
    _,slots,phase,_ = p["J"]["pattern"](90,3)
    (root/"slots.bin").write_bytes(bytes(slots))
    (root/"phases.bin").write_bytes(bytes(phase))
    with (root/"shared-schedule.csv").open("x",encoding="ascii",newline="") as f, \
         (root/"shared-cuts.csv").open("x",encoding="ascii",newline="") as c:
        w = csv.writer(f,lineterminator="\n")
        cuts = csv.writer(c,lineterminator="\n")
        w.writerow(FIELDS)
        cuts.writerow(CUTS)
        for name,folder,_ in p["prepare"](root):
            if name=="defer":
                continue
            lags=[(folder/f"lag-1-{k}.bin").read_bytes() for k in range(4)]
            for bound,delay in bounds(lags):
                plan,rounds = build(phase,slots,delay)
                path=root/f"{name}-{bound}.bin"
                path.write_bytes(pack(plan))
                (root/f"{name}-{bound}-bounds.bin").write_bytes(delay)
                age=verify(path.read_bytes(),phase,slots,delay)
                witnesses=p["cuts"](phase,slots,delay,0,age)
                miss=p["verify_cuts"](phase,slots,delay,0,witnesses)
                check(miss==age.count(0),"incomplete optimality certificate")
                w.writerow([name,bound,max(delay),N,*audit(age),rounds])
                cuts.writerows([name,bound,*row] for row in witnesses)


if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("shared_schedule.py NEW_DIRECTORY")
    build_all(Path(sys.argv[1]))
