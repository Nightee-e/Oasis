"""Causal replay of one directed trunk under an existing fixed D calendar.

Capture input is the local receipt time before the *next* serial service.
Only the original friend slots belonging to this pair of regions are used.
"""
from pathlib import Path
from heapq import heappush, heappop
from struct import iter_unpack
from runpy import run_path
import csv
import sys

# Units: thirds of a ns. 168 B at 1 Gbit/s takes exactly 1,344 ns.
DURATION, PERIOD, DEAD = 4032, 1_500_000_000, 24_000_000
TOTAL, PHASES = 1250, 50
audit = run_path(str(Path(__file__).with_name("audit_pose_udp.py")))
BINS = audit["phase_table"]()


def phases(lag):
    if lag == 3:
        return BINS
    with Path(__file__).with_name("trunk-inputs.csv").open() as f:
        row = next(r for r in csv.reader(f) if int(r[0])==lag)
    bins = [i for i,n in enumerate(row[1:]) for _ in range(int(n))]
    check(len(bins)==TOTAL and len(row)==51,"sampling plan")
    return bins


def check(value,why):
    if not value:
        raise ValueError(why)


def calendar(path,lag=3):
    bins = phases(lag)
    with path.open() as source:
        rows = sorted(tuple(map(int,row)) for row in csv.reader(source))
    check(len(rows)==len(bins)*30,"count")
    by_colour = {}
    for i,(at,colour) in enumerate(rows):
        check(0<=at<PERIOD and 0<=colour<len(bins),"index")
        check(at-rows[i-1][0]+(PERIOD if i==0 else 0)>=DURATION,"overlap")
        tick,phase = divmod(at-bins[colour]*1_000_000,50_000_000)
        check(lag*1_000_000<=phase<=DEAD-DURATION,"outside service window")
        key = (tick%30,colour)
        check(key not in by_colour,"repeated")
        by_colour[key] = phase
    return [at+r*PERIOD for r in range(3) for at,_ in rows],by_colour


def serve(events, slots):
    """Times are independent of the ordinal in the burst. One indivisible job per slot."""
    events.sort()
    completed = 0
    ready = []
    i = 0
    for at in slots:
        while i < len(events) and events[i][0]<=at:
            heappush(ready,events[i][1])
            i += 1
        while ready and ready[0]<at+DURATION:
            heappop(ready)
        if ready:
            heappop(ready)
            completed += 1
    return completed


def replay(path, slots, table, lag=3, details=False):
    bins = phases(lag)
    call_late = ready_late = max_late = 0
    complete = [0]*TOTAL
    raw = path.read_bytes()
    check(len(raw)==24*TOTAL*60,"file length")
    local = fixed = total = ready_by_one = 0
    arrivals = []
    for i,(call,done,seen) in enumerate(iter_unpack("<QQQ",raw)):
        tick,group = divmod(i,TOTAL)
        nominal = (tick*50+bins[group])*1_000_000
        original = nominal//3*3  # measured experiment used nanosecond floor
        due = original+DEAD
        if not seen:
            continue
        check(done and seen>=call and call*3>=original,"time order")
        total += 1
        at = 3*seen
        planned = nominal+table[tick%30,group]
        ready_by_one += at<=original+3_000_000
        local += at<=due
        call_late += 3*call > original+lag*1_000_000
        ready_late += at > original+lag*1_000_000
        max_late = max(max_late,seen-original//3)
        ok = at<=planned and planned+DURATION<=due
        fixed += ok
        complete[group] += ok
        arrivals.append((at,due))
    flexible = serve(arrivals,slots)
    check(fixed<=flexible<=local<=total<=TOTAL*60,"accounting")
    outcome = total,ready_by_one,local,fixed,flexible
    if details:
        return (*outcome,call_late,ready_late,max_late,complete.count(60),min(complete))
    return outcome


def shifted(folder):
    from itertools import permutations
    rows = audit["read_csv"](folder/"shift.csv")
    check([(r["trial"],r["lag"]) for r in rows]==[(i,lag) for i,order in
        enumerate(permutations((3,12,14))) for lag in order],"all six orders")
    plans = {lag:calendar(folder/f"slots-{lag}.csv",lag) for lag in (3,12,14)}
    print("trial,lag,read,ready_1ms,local_8ms,fixed_8ms,pooled_8ms,call_late,ready_late,max_ns,perfect_groups,worst_group,elapsed_ns,cpu_ns")
    for r in rows:
        lag = r["lag"]
        suffix = f'{r["trial"]}-{lag}'
        data = folder/"shift"
        info, = audit["read_csv"](data/f"run{suffix}.csv")
        check(list(info.values())==[8,1,1,0,0,1000],"application checks")
        measured = replay(data/suffix/"00.bin",*plans[lag],lag,True)
        print(r["trial"],lag,*measured,r["elapsed_ns"],r["cpu_ns"],sep=",",flush=True)


if __name__ == "__main__" and len(sys.argv)==2:
    shifted(Path(sys.argv[1]))
elif __name__ == "__main__":
    slots,table = calendar(Path(sys.argv[1]))
    print("pair,short,read,ready_1ms,local_8ms,fixed_8ms,pooled_8ms")
    for i in range(8):
        for short in (i%2,1-i%2):
            path = Path(sys.argv[2])/f"p{i}-{short}"/"00.bin"
            print(i,short,*replay(path,slots,table),sep=",",flush=True)
