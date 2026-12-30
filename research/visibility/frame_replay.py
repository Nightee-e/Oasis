"""Rebuild the Mac summary from private relative timestamps, sizing every charged packet."""
from pathlib import Path
from runpy import run_path
from struct import iter_unpack
from functools import lru_cache
import csv
import sys

ROOT = Path(__file__).resolve().parent
m = run_path(str(ROOT/"smooth_slots.py"))
elastic = run_path(str(ROOT/"elastic_slots.py"))
design = run_path(str(ROOT/"frame_driver.py"))["design"]
check = m["check"]
K = m["K"]
DEAD = 8_000_000
FIELDS = ("trial hz width failed bad duplicate elapsed_ns cpu_ns packets app_B received by_call "
          "by_plan ready_1ms ready_4ms late_call missed_groups worst local_streak "
          "call95_ns p50_ns p95_ns p99_ns max_ns slot_440 worst_440 streak_440 slot_cap early_440 early_worst early_last_ns flex_B flex_tick_B flex_hit flex_worst flex_last_ns").split()


@lru_cache(None)
def table(hz,size,offset=None):
    return list(m["reservations"](hz,size,offset))


@lru_cache(None)
def variable(hz,width):
    if hz==90 and width==102:
        return -1,-1,None
    size = 811 if width==50 else 856
    budget = 20833 if hz==60 else 16542
    jobs = elastic["plan"](hz,budget,size)
    return size,budget,elastic["times"](hz,budget,size,jobs)


def rows(path):
    with path.open(encoding="ascii",newline="") as f:
        return [{k:int(v) for k,v in row.items()} for row in csv.DictReader(f)]


def stats(flags):
    counts = [0]*K
    gap = [0]*K
    longest = 0
    for i,ok in enumerate(flags):
        g = i%K
        counts[g] += ok
        gap[g] = 0 if ok else gap[g]+1
        longest = max(longest,gap[g])
    return sum(flags),min(counts),longest,counts.count(0)


def quant(values,p):
    return values[(p*len(values)-1)//100] if values else -1


def replay(root,row):
    trial,hz,width = row["trial"],row["hz"],row["width"]
    n = K*hz
    raw = (root/f"{trial}-{hz}-{width}.bin").read_bytes()
    check(len(raw)==24*n,"length")
    local = [False]*n
    fixed = [False]*n
    at_cap = [False]*n
    early = [False]*n
    latest = -1
    box,budget,appointments = variable(hz,width)
    flex = [False]*n
    last = -1
    delay,launch = [],[]
    after = late = failed = 0
    scale = hz//10
    baseline = table(hz,440)
    first = table(hz,440,0)
    upper = table(hz,m["cut"](hz)[-1])
    for i,(call,done,seen) in enumerate(iter_unpack("<QQQ",raw)):
        start,at = baseline[i]
        check(start==first[i][0]==upper[i][0] and call>=start,"start")
        launch.append(call-start)
        failed += not done
        check((not done and not seen) or (done and done>=call),"send")
        if not seen:
            continue
        check(seen>=call,"decode")
        delay.append(seen-start)
        after += seen-call<=DEAD
        late += call-start>DEAD
        local[i] = seen-start<=DEAD
        if appointments is not None:
            origin,begin,finish,den = appointments[i]
            check(origin==start,"sampling")
            flex[i] = seen*den<=begin
            if flex[i]:
                last = max(last,(finish+den-1)//den-start)
        if width==50:
            fixed[i] = seen*scale<=at
            at_cap[i] = seen*scale<=upper[i][1]
            early[i] = seen*scale<=first[i][1]
            if early[i]:
                end = (first[i][1]+scale-1)//scale + 440*8
                latest = max(latest,end-start)
    check(failed==row["failed"],"sends")
    delay.sort()
    launch.sort()
    timely,worst,streak,starved = stats(local)
    slots = (*stats(fixed)[:3],sum(at_cap),sum(early),stats(early)[1],latest) if width==50 else (-1,)*7
    variable_stats = (box,budget,sum(flex),stats(flex)[1],last) if appointments is not None else (-1,)*5
    return [*[row[k] for k in FIELDS[:8]],n,(12+8*width)*(n-failed),len(delay),after,timely,
            sum(x<=1_000_000 for x in delay),sum(x<=4_000_000 for x in delay),
            late,starved,worst,streak,quant(launch,95),
            *[quant(delay,p) for p in [50,95,99,100]],*slots,*variable_stats]


def audit(data):
    check([(r["trial"],r["hz"],r["width"]) for r in data]==list(design()),"order")
    for r in data:
        hz,b = r["hz"],r["width"]
        n = K*hz
        check(r["packets"]==n and r["app_B"]==(12+8*b)*(n-r["failed"]),"size")
        check(0<=r["ready_1ms"]<=r["ready_4ms"]<=r["by_plan"]<=r["by_call"]<=
              r["received"]<=n-r["failed"]<=n,"counts")
        check(0<=r["late_call"]<=r["received"]-r["by_plan"],"late call")
        check(0<=r["worst"]<=hz and 0<=r["missed_groups"]<=K,"worst")
        check((r["missed_groups"]>0)==(r["worst"]==0),"no timely receipt")
        check(K*r["worst"]<=r["by_plan"]<=(K-1)*hz+r["worst"],"group total")
        check(0<=r["local_streak"]<=hz-r["worst"],"streak")
        check(-1<=r["p50_ns"]<=r["p95_ns"]<=r["p99_ns"]<=r["max_ns"],"quantiles")
        if hz==90 and b==102:
            check(all(r[k]==-1 for k in FIELDS[-5:]),"no raw 90 Hz reservation")
        else:
            check(r["flex_B"]==(811 if b==50 else 856),"fixed charge")
            check(r["flex_tick_B"]==(20833 if hz==60 else 16542),"port rate")
            check(r["ready_1ms"]<=r["flex_hit"]<=r["by_plan"],"flexible reservation")
            check(0<=r["flex_worst"]<=r["worst"] and -1<=r["flex_last_ns"]<=DEAD,"flexible groups")
        if b==50:
            check(r["ready_1ms"]<=r["early_440"]<=r["slot_440"] and
                  0<=r["early_worst"]<=r["worst_440"],"early reservations")
            check(-1<=r["early_last_ns"]<=1_000_001+8*(319+13*440),"early finish")
            check(r["ready_4ms"]<=r["slot_440"]<=r["by_plan"] and
                  r["ready_4ms"]<=r["slot_cap"]<=r["by_plan"],"deadlines")
            check(0<=r["worst_440"]<=r["worst"] and
                  r["local_streak"]<=r["streak_440"]<=hz-r["worst_440"],"groups")
            check(K*r["worst_440"]<=r["slot_440"]<=(K-1)*hz+r["worst_440"],"slot total")
        else:
            check(all(r[k]==-1 for k in FIELDS[-12:-5]),"raw reservation unavailable")


if __name__=="__main__":
    if sys.argv[1:]:
        folder = Path(sys.argv[1])
        summary = [replay(folder,r) for r in rows(folder/"summary.csv")]
        audit([dict(zip(FIELDS,r)) for r in summary])
        csv.writer(sys.stdout,lineterminator="\n").writerows([FIELDS,*summary])
    else:
        data = rows(ROOT/"frame-udp-mac.csv")
        audit(data)
        for h,b in [(60,102),(60,50),(90,102),(90,50)]:
            group = [r for r in data if r["hz"]==h and r["width"]==b]
            total = lambda k:sum(r[k] for r in group)
            print(h,b,{k:total(k) for k in ("packets","received","by_call","by_plan","ready_1ms",
                  "ready_4ms","late_call","slot_440","slot_cap","early_440","flex_hit") if total(k)>=0},
                  "worst",min(r["worst"] for r in group),"worst_440",min(r["worst_440"] for r in group),
                  "max_ns",max(r["max_ns"] for r in group),"CPU seconds",total("cpu_ns")/1e9)
