"""Cross-check each T priority policy against the previous unmodified deadline queue."""
import csv
from pathlib import Path
from runpy import run_path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
joint = run_path(str(HERE/"joint_windows.py"))
check,rows = joint["check"],joint["rows"]
KEY = "fast trial plan side stride".split()
BASE = dict(lost="lost",late="late",base="done",base_min="worst",base_run="streak",
            base_empty="empty",base_stale="stale",base_tail="worst_stale",base_gap="max_gap")
TOTAL = "ready base repair base_stale repair_stale gained lost_after more less".split()
PEAK = "ready_run base_run repair_run base_peak repair_peak base_gap repair_gap".split()
FIELDS = ["source","fast","plan","case","mode","jobs",*TOTAL,"base_min","repair_min",*PEAK]


def audit(r,old):
    check(all(r[k]==old[v] for k,v in BASE.items()),"different baseline")
    check(r["ready"]+r["late"]+r["lost"]==900000,"input")
    check(r["base"]+r["gained"]==r["repair"]+r["lost_after"],"balance")
    check(0<=r["gained"]<=r["ready"]-r["base"] and
          0<=r["lost_after"]<=r["base"],"changed receipts")
    check(0<=r["more"]<=r["gained"] and 0<=r["less"]<=r["lost_after"]
          and r["more"]+r["less"]<=1250,"changed groups")
    for key in ("base","repair"):
        check(0<=r[key+"_min"]<=r["ready_min"]<=720 and
              1250*r[key+"_min"]<=r[key]<=min(r["ready"],720*1249+r[key+"_min"]),"group minimum")
        check(r[key+"_run"]>=r["ready_run"] and r[key+"_stale"]>=r["ready_stale"],"lower bound")


def summarize(name,mode,data,baseline):
    def key(r):
        return tuple(r[k] for k in KEY)
    equal = mode in ("ties","equal")
    control = {key(r):r for r in baseline if r["stride"]<=(-5 if equal else 0)}
    check(len(data)==len(control) and {key(r) for r in data}==set(control),"case coverage")
    for r in data:
        audit(r,control[key(r)])
        if equal:
            check(r["base"]==r["repair"],"fixed-price throughput changed")
    for fast in sorted({r["fast"] for r in data}):
        for plan in (2,3):
            for label,codes in (("flat",[-5]),("sync",range(-4,0)),("mixed",[0])):
                if equal and label!="flat":
                    continue
                g = [r for r in data if r["fast"]==fast and r["plan"]==plan and r["stride"] in codes]
                yield [name,fast,plan,label,mode,900000*len(g),
                       *(sum(r[k] for r in g) for k in TOTAL),
                       min(r["base_min"] for r in g),min(r["repair_min"] for r in g),
                       *(max(r[k] for r in g) for k in PEAK)]


def compare(exe,folder,equal):
    for label in joint["SOURCES"]:
        base = rows(folder/f"{label}-out.csv")
        for mode in (("ties","equal") if equal else ("fair","60","51","42")):
            flag = ["--guard",mode] if mode.isdecimal() else ["--"+mode]
            target = folder/f"{label}-fair-{mode}.csv"
            with target.open("xb") as f:
                subprocess.run([exe,folder/label,"4",*flag],stdout=f,check=True)
            yield from summarize(label,mode,rows(target),base)


if __name__=="__main__":
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(FIELDS)
    check(sys.argv[3:] in ([],["--equal"]),"expected EXE DIRECTORY [--equal]")
    out.writerows(compare(Path(sys.argv[1]).resolve(),Path(sys.argv[2]),bool(sys.argv[3:])))
