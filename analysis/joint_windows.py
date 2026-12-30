"""Replay the same 90 Hz low-peak gates and delivery charges on both calendars."""
from math import gcd
from pathlib import Path
from runpy import run_path
import csv
import subprocess
import sys

HERE = Path(__file__).resolve().parent
MAC = HERE.parent/"research"/"visibility"
gates = run_path(str(MAC/"joint_input.py"))
p = gates["wire"]["p"]
rows,check = p["f"]["rows"],p["check"]
SOURCES = ("mac","first","second","one","two")


def capture(folder):
    data = rows(folder/"summary.csv")
    expected = [(t,h,1 if b==102 else 2) for t,h,b in p["f"]["design"]()]
    check([(r["trial"],r["hz"],r["lanes"]) for r in data]==expected,"paired trials")
    with (folder/"fast-pairs.csv").open("x",encoding="ascii",newline="") as f:
        writer = csv.writer(f,lineterminator="\n")
        writer.writerow(["lanes","service",*p["FIELDS"]])
        for r in data:
            h,lane = r["hz"],r["lanes"]
            check(r["width"]==50 and r["adaptive"]==2,"low peak")
            for service in ([2,3] if h==90 else [2]):
                result = p["replay"](folder/str(lane),r,service if h==90 else None)
                writer.writerow([lane,service,*result])
    phases = p["pattern"](90,2)[2]
    for lane,name in enumerate(("one","two"),1):
        with (folder/f"{name}.csv").open("x",encoding="ascii",newline="") as f:
            out = csv.writer(f,lineterminator="\n")
            out.writerow(gates["FIELDS"])
            for t in range(4):
                out.writerows(gates["ranges"](folder/str(lane)/f"{t}-90-2.bin",1,t,phases))


TYPES = ("flat","sync","mixed","shift")
TOTALS = ("lost","late","queue_drop","done","fluid_short","whole_short","stale")
FIELDS = ["source","fast","plan","case","jobs",*TOTALS,"worst","streak","empty","worst_stale","max_gap"]


def account(r):
    check(sum(r[k] for k in TOTALS[:4])==900000,"conservation")
    check(0<=r["fluid_short"]<=r["whole_short"]<=r["charged"],"byte cost")
    check(0<=r["worst"]<=720 and 1250*r["worst"]<=r["done"]<=1249*720+r["worst"],"per group")
    check(0<=r["streak"]<=720-r["worst"] and (r["empty"]==0)==(r["worst"]>0),"streak")
    check(0<=r["worst_stale"]<=72000 and r["worst_stale"]<=r["stale"]<=1250*r["worst_stale"],"age")


def aggregate(label,data,arrivals):
    cases = [(0,-5)]+[(d,s) for d in (0,1) for s in range(-4,144) if s<=0 or gcd(s,144)==1]
    expected = [(b,i,t,d,s) for b,i in sorted(arrivals) for t in (2,3) for d,s in cases]
    keys = [(r["fast"],r["trial"],r["plan"],r["side"],r["stride"]) for r in data]
    check(keys==expected,"all cases")
    lags = {k:(v.count(63)*8,v.count(64)*8) for k,v in arrivals.items()}
    for r in data:
        account(r)
        check(lags[r["fast"],r["trial"]]==(r["late"],r["lost"]),"input lag counts")
    def kind(s):
        return "flat" if s==-5 else "sync" if s<0 else "mixed" if s==0 else "shift"
    for fast in sorted({b for b,_ in arrivals}):
        for plan in (2,3):
            for tag in TYPES:
                g = [r for r in data if (r["fast"],r["plan"],kind(r["stride"]))==(fast,plan,tag)]
                yield [label,fast,plan,tag,len(g)*900000,*(sum(r[k] for r in g) for k in TOTALS),
                       min(r["worst"] for r in g),
                       *(max(r[k] for r in g) for k in ("streak","empty","worst_stale","max_gap"))]


def replay(exe,folder):
    import zipfile
    folder.mkdir()
    with zipfile.ZipFile(HERE/"windows-gates.zip") as archive:
        out = csv.writer(sys.stdout,lineterminator="\n")
        out.writerow(FIELDS)
        for label in SOURCES:
            source = MAC/"joint-lags.csv"
            if label!="mac":
                source = folder/f"gate-{label}.csv"
                source.write_bytes(archive.read(source.name))
            gates["inputs"](source,folder/label)
            target = folder/f"{label}-out.csv"
            with target.open("xb") as f:
                subprocess.run([exe,folder/label,"4"],stdout=f,check=True)
            out.writerows(aggregate(label,rows(target),gates["gates"](source)))


def summary():
    with (HERE/"joint-summary.csv").open(encoding="ascii",newline="") as f:
        reader = csv.DictReader(f)
        check(reader.fieldnames==FIELDS,"columns")
        return list(reader)


if __name__=="__main__":
    if sys.argv[1:2]==["--capture"]:
        capture(Path(sys.argv[2]))
    elif sys.argv[1:2]==["--replay"]:
        replay(Path(sys.argv[2]).resolve(),Path(sys.argv[3]))
    else:
        for r in summary():
            if r["case"]=="mixed":
                print(r["source"],r["fast"],r["plan"],r["done"],"/",r["jobs"],
                      "worst",r["worst"],"max gap ms",round(int(r["max_gap"])/9,3))
