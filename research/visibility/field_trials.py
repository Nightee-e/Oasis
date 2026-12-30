"""90 Hz 50 B frames, alternating or low-peak schedule, reference or fast fields."""
from pathlib import Path
from runpy import run_path
from time import monotonic_ns
from struct import iter_unpack
from statistics import median
import subprocess
import csv
import sys

ROOT = Path(__file__).resolve().parent
p = run_path(str(ROOT/"peak_replay.py"))
f = p["f"]
check = p["check"]
KEYS = ["fast",*p["FIELDS"],"call_max_ns","last_start_ns","last_caught_ns","min_slack_ns",
        "miss_call","miss_decode"]


def detail(folder,row):
    path = folder/str(row["fast"])
    result = p["replay"](path,row)
    i,h,plan = result[:3]
    _,jobs = p["opportunities"](h,plan)
    raw = (path/f"{i}-{h}-{plan}.bin").read_bytes()
    latest = launch = caught = -1
    miss_call = miss_decode = 0
    slack = None
    for (nom,at,finish,den),(call,_,seen) in zip(jobs,iter_unpack("<QQQ",raw)):
        launch = max(launch,call-nom)
        last = at//den-nom
        latest = max(latest,last)
        if not seen:
            continue
        margin = at//den-seen
        slack = margin if slack is None else min(slack,margin)
        if margin>=0:
            caught = max(caught,last)
        elif call*den>at:
            miss_call += 1
        else:
            miss_decode += 1
    return [row["fast"],*result,launch,latest,caught,slack,miss_call,miss_decode]


def design():
    conditions = [(0,0),(0,1),(2,0),(2,1)]
    for i in range(4):
        for j in (0,1,3,2):
            yield i,*conditions[(i+j)%4]


def measure(exe,folder):
    from resource import getrusage,RUSAGE_CHILDREN
    def cpu():
        r = getrusage(RUSAGE_CHILDREN)
        return r.ru_utime+r.ru_stime
    folder.mkdir()
    for sub in ("0","1"):
        (folder/sub).mkdir()
    with (folder/"summary.csv").open("x",encoding="ascii") as out:
        print("trial,adaptive,fast,hz,width,failed,bad,duplicate,elapsed_ns,cpu_ns",file=out)
        for i,plan,fast in design():
            args = [exe,"90","50",folder/str(fast)/f"{i}-90-{plan}.bin"]
            if plan:
                args.append("low")
            if fast:
                args.append("fast")
            start,c = monotonic_ns(),cpu()
            r = subprocess.run(args,capture_output=True,check=True,text=True)
            elapsed,used = monotonic_ns()-start,round((cpu()-c)*1e9)
            print(i,plan,fast,r.stdout.strip(),elapsed,used,sep=",",file=out,flush=True)


def validate(data):
    check([(r["trial"],r["adaptive"],r["fast"]) for r in data]==list(design()),"order")
    for r in data:
        check(r["hz"]==90 and r["n"]==112500 and r["charge"]==(578 if not r["adaptive"] else 596),
              "setting")
        check(0<=r["ready_1ms"]<=r["fixed"]<=r["by_plan"]<=r["by_call"]<=r["received"]
              <=112500-r["failed"],"counts")
        check(1250*r["worst"]<=r["fixed"]<=1249*90+r["worst"] and
              0<=r["streak"]<=90-r["worst"],"worst")
        check(r["fixed"]+r["miss_call"]+r["miss_decode"]==r["received"],"late origin")
        check(-1<=r["last_caught_ns"]<=r["last_start_ns"]<=8_000_000,"slot")
        check(-1<=r["p50_ns"]<=r["p95_ns"]<=r["p99_ns"]<=r["max_ns"],"delays")


def report():
    data = f["rows"](ROOT/"fields-mac.csv")
    check([(r["trial"],r["fast"]) for r in data]==[(i,j) for i in range(8) for j in (i%2,1-i%2)],
          "pairs")
    for b in (0,1):
        print("fast",b,"median ns per frame",
              *(median(r[k]/r["count"] for r in data if r["fast"]==b) for k in ("pack_ns","unpack_ns")))
    rows = f["rows"](ROOT/"fields-udp-mac.csv")
    validate(rows)
    for flag in (0,2):
        for b in (0,1):
            group = [r for r in rows if r["adaptive"]==flag and r["fast"]==b]
            print("plan",flag,"fast",b,
                  {k:sum(r[k] for r in group) for k in ("n","received","by_plan","ready_1ms","fixed","cpu_ns")},
                  "worst",min(r["worst"] for r in group),"max_ns",max(r["max_ns"] for r in group),
                  "fixed each",[r["fixed"] for r in group])


if __name__=="__main__":
    if len(sys.argv)==3:
        measure(sys.argv[1],Path(sys.argv[2]))
    elif len(sys.argv)==2:
        folder = Path(sys.argv[1])
        records = [detail(folder,r)
                   for r in f["rows"](folder/"summary.csv")]
        validate([dict(zip(KEYS,r)) for r in records])
        csv.writer(sys.stdout,lineterminator="\n").writerows([KEYS,*records])
    else:
        report()
