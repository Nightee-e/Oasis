"""Rebuild cross-host comparisons. Uses only quantised readiness and public calendars."""
import csv
from collections import defaultdict
from pathlib import Path
from runpy import run_path
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
WIN = HERE.parents[1]/"analysis"
j = run_path(str(HERE/"joint_input.py"))
check = j["check"]
SOURCES = ("mac","first","second","one","two")
POLICIES = ("fair","60","51","42","ties","equal")
JOBS = 900000
FIELDS = ("source fast plan case rule jobs late lost ready_min ready_run ready_stale ready_peak "
          "queue_drop done worst streak empty stale worst_stale peak max_gap gained lost_after "
          "more less rounds").split()


def ideal(data):
    """Independent oracle using one second only. Each result repeats eight times."""
    worst,run,empty,stale,tail,peak = 720,0,0,0,0,0
    for group in range(1250):
        available = [(k,v) for k,v in enumerate(data[group::1250]) if v<=62]
        worst = min(worst,8*len(available))
        if not available:
            empty += 1
            run = 720
            tail = 72000
            stale += 72000
            continue
        overdue = 0
        last = available[-1][0]-90
        for k,lag in available:
            end = 100*(k-last)+10+lag
            run = max(run,k-last-1)
            peak = max(peak,end)
            overdue += max(0,end-270)
            last = k
        stale += 8*overdue
        tail = max(tail,8*overdue)
    late,lost = 8*data.count(63),8*data.count(64)
    return (late,lost,JOBS-late-lost,worst,run,empty,stale,tail,peak)


def validate(r,bound):
    keys = "late lost ready ready_min ready_run ready_empty ready_stale ready_tail ready_peak"
    check(tuple(r[k] for k in keys.split())==bound,"ingress oracle")
    check(2<=r["rounds"]<=8,"period did not close")
    for p in ("repair","base"):
        done = r[p]
        check(0<=done<=r["ready"] and r[p+"_min"]<=r["ready_min"],"input limit")
        check(r[p+"_run"]>=r["ready_run"] and r[p+"_stale"]>=r["ready_stale"],"age limit")
        check(r[p+"_min"]*1250<=done<=1249*720+r[p+"_min"],"minimum")
        check((r[p+"_min"]==0)==(r[p+"_empty"]>0),"empty")
        check(0<=r[p+"_tail"]<=72000 and r[p+"_tail"]<=r[p+"_stale"]<=1250*r[p+"_tail"],"tail")
        check(0<=r[p+"_gap"]<=72000 and 0<=r[p+"_run"]<=720-r[p+"_min"],"gap")
        check(bool(r[p+"_stale"])==(r[p+"_peak"]>270 or r[p+"_empty"]>0),"threshold")
    check(r["base"]+r["gained"]==r["repair"]+r["lost_after"],"overlap")
    check(0<=r["more"]<=r["gained"]<=r["ready"]-r["base"],"gained")
    check(0<=r["less"]<=r["lost_after"]<=r["ready"]-r["repair"],"lost")
    check(r["more"]+r["less"]<=1250,"groups")


def collect(label,folder,inputs):
    bounds = {k:ideal(v) for k,v in inputs.items()}
    base = {}
    fixed = set()
    for policy in POLICIES:
        with (folder/f"{label}-{policy}.csv").open(encoding="utf-8-sig",newline="") as f:
            rows = [{k:int(v) for k,v in row.items()} for row in csv.DictReader(f)]
        grouped = defaultdict(list)
        keys = set()
        for r in rows:
            key = tuple(r[k] for k in ("fast","trial","plan","side","stride"))
            fast,trial,plan,side,stride = key
            check(key not in keys,"duplicate")
            keys.add(key)
            check(plan in (2,3) and (side==0 or (side==1 and stride!=-5)) and -5<=stride<=0,"case")
            validate(r,bounds[fast,trial])
            tag = "flat" if stride==-5 else "mixed" if not stride else "sync"
            if tag=="flat":
                fixed.add(key)
            if policy in ("ties","equal"):
                check(tag=="flat" and r["repair"]==r["base"],"count-optimal")
            if policy=="fair":
                base[key] = r
            check(all(r[k]==base[key][k] for k in r if k.startswith("base")),"baseline")
            grouped[fast,plan,tag].append(r)
        check(keys==(fixed if policy in ("ties","equal") else set(base)),"missing rows")
        check(len(base)==22*len(inputs),"case count")
        for (fast,plan,tag),g in sorted(grouped.items()):
            for mode in (("base","fair") if policy=="fair" else (policy,)):
                p = "base" if mode=="base" else "repair"
                def total(k):
                    return sum(r[k] for r in g)
                def hi(k):
                    return max(r[k] for r in g)
                def lo(k):
                    return min(r[k] for r in g)
                change = [0]*4 if p=="base" else [total(k) for k in ("gained","lost_after","more","less")]
                yield [label,fast,plan,tag,mode,JOBS*len(g),total("late"),total("lost"),
                       lo("ready_min"),hi("ready_run"),total("ready_stale"),hi("ready_peak"),
                       total("ready")-total(p),total(p),lo(p+"_min"),hi(p+"_run"),hi(p+"_empty"),
                       total(p+"_stale"),hi(p+"_tail"),hi(p+"_peak"),hi(p+"_gap"),*change,
                       0 if p=="base" else hi("rounds")]


def rebuild(exe,folder):
    folder.mkdir()
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(FIELDS)
    with zipfile.ZipFile(WIN/"windows-gates.zip") as archive:
        for label in SOURCES:
            source = HERE/"joint-lags.csv"
            if label!="mac":
                source = folder/f"gate-{label}.csv"
                source.write_bytes(archive.read(source.name))
            j["inputs"](source,folder/label)
            for policy in POLICIES:
                flags = ["--guard",policy] if policy.isdigit() else ["--"+policy]
                with (folder/f"{label}-{policy}.csv").open("xb") as f:
                    subprocess.run([exe,folder/label,"4",*flags],check=True,stdout=f)
            out.writerows(collect(label,folder,j["gates"](source)))


if __name__=="__main__":
    if len(sys.argv)!=3:
        raise SystemExit("fair_report.py EXE NEW_DIRECTORY")
    rebuild(Path(sys.argv[1]).resolve(),Path(sys.argv[2]))
