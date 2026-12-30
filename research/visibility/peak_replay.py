"""Run the same 50 B encoder at the original and the newly chosen sampling phases."""
from functools import lru_cache
from pathlib import Path
from runpy import run_path
from struct import iter_unpack
import csv
import sys

HERE = Path(__file__).resolve().parent
a = run_path(str(HERE/"adaptive_slots.py"))
f = run_path(str(HERE/"frame_replay.py"))
check = a["check"]
K = 1250
FIELDS = ("trial hz adaptive charge n failed bad duplicate received by_call by_plan "
          "late_call_1ms ready_1ms fixed worst streak call95_ns p50_ns p95_ns p99_ns "
          "max_ns last_finish_ns elapsed_ns cpu_ns").split()


@lru_cache(None)
def pattern(hz,plan=1):
    data = a["records"](hz) if plan==1 else run_path(str(HERE/"low_peak.py"))["records"]()
    if plan==3:
        check(hz==90,"window plan is only available at 90 Hz")
        data = [run_path(str(HERE/"window_floor.py"))["stored"]()]
    row, = (r for r in data if r[2]==K and r[0]==hz)
    a["verify"](*row)
    _,price,k,first,counts,slots = row
    check(first==0,"first ordinal")
    high,_,_ = a["m"]["streams"](hz)
    budget = 1250000//hz
    starts,crosses,_ = a["residual"](high,slots,budget,price)
    carry = [0]
    for i,x in enumerate(starts):
        used = carry[-1]+price*slots[i]+high[i]+x*320
        carry.append(max(0,used-budget))
        check(0<=carry[-1]<320 and bool(carry[-1])==crosses[i],"spill")
    phases = [i for i,n in enumerate(counts) for _ in range(n)]
    return price,slots,phases,carry[:-1]


@lru_cache(None)
def opportunities(hz,adaptive):
    if not adaptive:
        price = 867 if hz==60 else 578
        b = 1250000//hz
        e = a["elastic"]
        return price,e["times"](hz,b,price,e["plan"](hz,b,price))
    price,slots,phases,carry = pattern(hz,adaptive)
    out = []
    scale = hz//10
    den = (1250000//hz)*scale
    for i,n in enumerate(slots):
        for j in range(n):
            cycle,g = divmod(len(out),K)
            start = (100*cycle+phases[g])*1_000_000//scale
            begin = ((i+scale)*(1250000//hz)+carry[i]+j*price)*1_000_000
            end = begin+price*1_000_000
            check(begin>=(start+1_000_000)*den and end<=(start+8_000_000)*den,"deadline")
            out.append((start,begin,end,den))
    check(len(out)==K*hz,"length")
    return price,out


def replay(folder,r,service=None):
    trial,hz,adaptive = (r[k] for k in FIELDS[:3])
    if service is not None:
        check(hz==90 and adaptive==2 and service in (2,3),"incompatible plan")
        check(pattern(hz,adaptive)[2]==pattern(hz,service)[2],"changed sampling")
    price,table = opportunities(hz,adaptive if service is None else service)
    n = len(table)
    raw = (folder/f"{trial}-{hz}-{adaptive}.bin").read_bytes()
    check(len(raw)==n*24 and r["width"]==50,"trace")
    seen = [False]*n
    after = early = local = failures = 0
    launch = []
    delay = []
    last = -1
    for i,(call,done,ready) in enumerate(iter_unpack("<QQQ",raw)):
        start,at,finish,den = table[i]
        launch.append(call-start)
        check(call>=start and ((not done and not ready) or done>=call),"order")
        failures += not done
        if not ready:
            continue
        check(ready>=call,"time")
        delay.append(ready-start)
        after += ready-call<=8_000_000
        early += ready-start<=1_000_000
        local += ready-start<=8_000_000
        seen[i] = ready*den<=at
        if seen[i]:
            last = max(last,(finish+den-1)//den-start)
    check(failures==r["failed"],"failed")
    delay.sort()
    launch.sort()
    return [trial,hz,adaptive,price,n,failures,r["bad"],r["duplicate"],len(delay),after,local,
            sum(x>1_000_000 for x in launch),early,*f["stats"](seen)[:3],f["quant"](launch,95),
            *[f["quant"](delay,q) for q in (50,95,99,100)],last,r["elapsed_ns"],r["cpu_ns"]]


def audit(data):
    offset = min(r["adaptive"] for r in data)
    check(offset in (0,1),"compare")
    check([(r["trial"],r["hz"],r["adaptive"]) for r in data]==
          [(i,h,offset+int(b==50)) for i,h,b in f["design"]()],"order")
    for r in data:
        hz,n = r["hz"],r["n"]
        check(n==hz*K and r["charge"]==opportunities(hz,r["adaptive"])[0],"size")
        check(0<=r["ready_1ms"]<=r["fixed"]<=r["by_plan"]<=r["by_call"]<=r["received"]
              <=n-r["failed"]<=n,"times")
        check(0<=r["worst"]<=hz and K*r["worst"]<=r["fixed"]<=(K-1)*hz+r["worst"],"groups")
        check(0<=r["streak"]<=hz-r["worst"] and -1<=r["last_finish_ns"]<=8_000_000,"finish")
        check(-1<=r["p50_ns"]<=r["p95_ns"]<=r["p99_ns"]<=r["max_ns"],"delays")


if __name__=="__main__":
    if sys.argv[1:]:
        folder = Path(sys.argv[1])
        summary = [replay(folder,r) for r in f["rows"](folder/"summary.csv")]
        audit([dict(zip(FIELDS,r)) for r in summary])
        csv.writer(sys.stdout,lineterminator="\n").writerows([FIELDS,*summary])
    else:
        for offset,name in enumerate(("peak-mac.csv","low-mac.csv")):
            data = f["rows"](HERE/name)
            audit(data)
            for h in (60,90):
                for flag in (offset,offset+1):
                    group = [r for r in data if (r["hz"],r["adaptive"])==(h,flag)]
                    print(h,flag,{k:sum(r[k] for r in group)
                                  for k in ("n","received","by_plan","late_call_1ms","ready_1ms","fixed","cpu_ns")},
                          "worst",min(r["worst"] for r in group),
                          "max_ns",max(r["max_ns"] for r in group),
                          "max p95",max(r["p95_ns"] for r in group))
