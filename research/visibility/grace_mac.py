"""Paired two-hop grace runs. Each pair uses the same selected nominal IDs."""
from pathlib import Path
from runpy import run_path
import csv
import sys

HERE = Path(__file__).resolve().parent
base = run_path(str(HERE/"serial_pairs.py"))
check = base["check"]
N = 450000
FIELDS = ("trial wide prep skip delayed delayed7 delayed8 seven min7 run7 floor7 "
          "groups7 expired skipped").split()+base["FIELDS"][3:]
TOTALS = ("selected absent late_input missed_gate passed delayed delayed7 delayed8 "
          "skipped out_failed lost late seven in_time groups7 groups79").split()
EXTREMES = "floor7 run7 floor run".split()
OUTPUT = ["wide","candidates",*TOTALS,*EXTREMES,"more7","more8","fewer_misses","both_better"]


def pairs(rows):
    check(len(rows)==32,"incomplete")
    result = {}
    for i,r in enumerate(rows):
        trial = i//8
        prep,skip = (trial+i//4)%2,(trial//2+i//2)%2
        wide = (trial+trial//2+prep+skip+i)%2
        check([r[k] for k in FIELDS[:4]]==[trial,wide,prep,skip],"order")
        check(r["lanes"]==2 and r["skipped"]==skip*r["expired"],"policy")
        check(r["expired"]<=r["passed"]-r["in_time"],"expired")
        base["verify"](r,prep,True)
        base["quality"](*(r[k] for k in ("seven","min7","run7","floor7","groups7")))
        check(r["seven"]<=r["slack500"] and r["min7"]<=r["min"] and
              r["floor7"]<=r["floor"] and r["run7"]>=r["run"] and
              r["groups7"]<=r["groups79"],"deadlines")
        d,x,y = (r[k] for k in ("delayed","delayed7","delayed8"))
        check(x<=y<=d<=wide*r["passed"],"delayed")
        check(0<=r["seven"]-x<=r["in_time"]-y<=r["passed"]-d,"other calls")
        check(r["tight"]<=r["passed"]-d,"early call")
        result.setdefault((trial,prep,skip),{})[wide] = r
    return list(result.values())


def summary(rows):
    runs = pairs(rows)
    for w in (0,1):
        part = [p[w] for p in runs]
        sums = [sum(r[k] for r in part) for k in TOTALS]
        worst = [(max if k.startswith("run") else min)(r[k] for r in part) for k in EXTREMES]
        wins = [sum(p[w][k]>p[1-w][k] for p in runs) for k in ("seven","in_time")]
        fewer = sum(p[w]["missed_gate"]<p[1-w]["missed_gate"] for p in runs)
        both = sum(all(p[w][k]>p[1-w][k] for k in ("seven","in_time")) for p in runs)
        yield [w,N*len(part),*sums,*worst,*wins,fewer,both]


if __name__=="__main__":
    data = Path(sys.argv[1]) if len(sys.argv)>1 else HERE/"grace-mac.csv"
    csv.writer(sys.stdout,lineterminator="\n").writerows([OUTPUT,*summary(base["read"](data,FIELDS))])
