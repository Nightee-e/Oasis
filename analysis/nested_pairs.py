"""Audit counterbalanced off/mixed/full UDP triples without treating optional IDs as mandatory."""
from collections import Counter
from pathlib import Path
from runpy import run_path
import sys

base = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/serial_pairs.py"))
check = base["check"]
FIELDS = ("trial prep mode required optional absent late_input missed_gate skipped failed lost late "
          "main8 min8 run8 floor8 groups8 main7 min7 run7 floor7 groups7 extra8 extra7 total_run "
          "total_floor total_groups gain8 drop8 gain7 drop7 gain_groups drop_groups "
          "main244 extra244 floor244 total244 main246 extra246 floor246 total246").split()
ORDERS = ("012","210","120","021","201","102")


def read(path):
    return base["read"](path,FIELDS)


def validate(r,off):
    p,m = r["prep"],r["mode"]
    n = r["required"]
    check(min(r.values())>=0 and n==4*(107430,106932)[p],"required")
    check(r["optional"]==4*((0,225,686),(0,262,838))[p][m],"optional")
    check(n==sum(r[k] for k in FIELDS[5:13]),"mandatory accounting")
    # Optional positions start in the last nine ticks. The positive charge
    # leaves strictly less than 1 ms, so a 7 ms receipt is impossible.
    check(r["extra7"]==0 and r["extra8"]<=r["optional"],"optional delivery")
    for suffix in ("7","8"):
        base["quality"](*(r[k+suffix] for k in ("main","min","run","floor","groups")))
    check(all(r[k+"7"]<=r[k+"8"] for k in ("main","min","floor","groups"))
          and r["run7"]>=r["run8"],"nested deadlines")
    check(r["floor8"]<=r["total_floor"]<=80-p and r["total_run"]<=r["run8"]
          and r["groups8"]<=r["total_groups"]<=min(1250,r["groups8"]+r["extra8"])
          and (r["total_groups"]==1250)==(r["total_floor"]>=79),"joint quality")
    if not r["extra8"]:
        check(r["floor8"]==r["total_floor"] and r["run8"]==r["total_run"],"empty layer")
    for size,field,suffix in ((n,"main8","8"),(n,"main7","7"),(1250,"groups8","_groups")):
        a,b = off[field],r[field]
        gain,drop = r["gain"+suffix],r["drop"+suffix]
        check(a+gain==b+drop and gain<=size-a and drop<=a and (m or not (gain or drop)),"matched IDs")
    for g in ("244","246"):
        main,extra,low,total = (r[k+g] for k in ("main","extra","floor","total"))
        check(r["floor8"]<=low<=80-p and r["min8"]<=main<=4*(80-p)
              and 4*low<=main<=270+low,"target main")
        check(extra<=4*m and low<=total<=low+min(extra,m) and r["total_floor"]<=total
              and 4*total<=main+extra<=270+total,"target total")
    check(r["extra244"]+r["extra246"]<=r["extra8"],"target extras")


def audit(rows):
    check(len(rows)==36,"incomplete triples")
    triples = {}
    for i in range(0,36,3):
        trial = i//6
        prep = (trial+i//3)%2
        part = rows[i:i+3]
        for r,m in zip(part,ORDERS[trial]):
            check([r[k] for k in FIELDS[:3]]==[trial,prep,int(m)],"execution order")
        triple = {r["mode"]:r for r in part}
        for r in part:
            validate(r,triple[0])
        triples[trial,prep] = triple
    return triples


def report(path):
    triples = audit(read(path))
    print(path)
    columns = ("required absent late_input missed_gate skipped failed lost late main8 optional extra8 "
               "main7 groups8 total_groups groups7 gain8 drop8 gain7 drop7 gain_groups drop_groups").split()
    print("mode",*columns,"floor8 run8 total_floor total_run")
    for mode in range(3):
        sample = [t[mode] for t in triples.values()]
        totals = sum((Counter(r) for r in sample),Counter())
        print(mode,*(totals[k] for k in columns),
              min(r["floor8"] for r in sample),max(r["run8"] for r in sample),
              min(r["total_floor"] for r in sample),max(r["total_run"] for r in sample))
        for prep in (0,1):
            gate = [r for r in sample if r["prep"]==prep]
            print("gate",prep,"groups",sum(r["groups8"] for r in gate),
                  "total",sum(r["total_groups"] for r in gate),
                  "main8",sum(r["main8"] for r in gate),"extra8",sum(r["extra8"] for r in gate))
            if mode:
                delta = [r["main8"]-triples[r["trial"],prep][0]["main8"] for r in gate]
                print("main8 changes",*delta,"total gains",
                      sum(d+r["extra8"]>0 for d,r in zip(delta,gate)))
        for g in ("244","246"):
            print(g,"main/extra",sum(r["main"+g] for r in sample),sum(r["extra"+g] for r in sample),
                  "passing before/after",*(sum(r[k+g]>=79 for r in sample) for k in ("floor","total")))
        if mode:
            for k in ("main8","groups8","total_groups","main7","groups7"):
                diff = [t[mode][k]-t[0][k] for t in triples.values()]
                print(k,"wins/ties/losses",sum(d>0 for d in diff),diff.count(0),sum(d<0 for d in diff))


if __name__=="__main__":
    for path in sys.argv[1:]:
        report(Path(path))
