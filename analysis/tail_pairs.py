"""Compare the 7 ms and 8 ms outcomes on the same two-hop sends."""
from pathlib import Path
from runpy import run_path
from collections import Counter
import sys

SRC = Path(__file__).resolve().parents[1]/"research"/"visibility"
base = run_path(str(SRC/"serial_pairs.py"))
check = base["check"]
fields = "trial spread prep skip seven min7 run7 floor7 groups7 expired skipped".split()+base["FIELDS"][3:]
grace = run_path(str(SRC/"grace_mac.py"))


def read(path):
    with path.open(encoding="ascii") as f:
        wide = f.readline().startswith("trial,wide,")
    return base["read"](path,grace["FIELDS"] if wide else fields)


def audit(rows):
    check(len(rows)==32,"incomplete")
    if "wide" in rows[0]:
        return {(p[0]["prep"],p[0]["skip"],p[0]["trial"]):p for p in grace["pairs"](rows)}
    loss = "half" in rows[0]
    keys = ("trial","half","prep","skip") if loss else fields[:4]
    pairs = {}
    for i,r in enumerate(rows):
        trial = i//8
        prep = (trial+i//4)%2
        skip = (trial//2+i//2)%2
        variant = (trial+trial//2+prep+skip+i)%2
        check(tuple(r[k] for k in keys)==(trial,variant,prep,skip),"pair order")
        check(r["lanes"]==2 and r["skipped"]==skip*r["expired"],"policy")
        check(r["expired"]<=r["passed"]-r["in_time"],"expired")
        base["verify"](r,prep,loss or variant,loss and variant)
        base["quality"](r["seven"],r["min7"],r["run7"],r["floor7"],r["groups7"])
        check(r["seven"]<=r["slack500"] and r["min7"]<=r["min"] and r["run7"]>=r["run"]
              and r["floor7"]<=r["floor"] and r["groups7"]<=r["groups79"],"non-nested")
        pairs.setdefault((prep,skip,trial),{})[variant] = r
    return pairs


def selection(s,root,gate):
    name = gate+"-rotated"
    data,phase,slots,delay = [(root/(f+".bin")).read_bytes() for f in
                              (name,"phases","slots",name+"-bounds")]
    ages = s["verify"](data,phase,slots,delay)
    return {i for i,v in enumerate(ages) if v},phase,delay


def shared_gain(old,new,extra):
    # All new-only IDs might have succeeded, across four nominal seconds.
    return max(0,new-old-4*extra)


def compare(reserve,spread,paths):
    s = run_path(str(SRC/"shared_schedule.py"))
    extra = []
    for gate in ("original","early"):
        a,p,lag = selection(s,reserve,gate)
        b,q,alt = selection(s,spread,gate)
        check(p==q and lag==alt,"inputs")
        extra.append(len(b-a))
        print(gate,"common old-only new-only",len(a&b),len(a-b),len(b-a))
    for path in paths:
        print(path)
        pairs = audit(read(path))
        same_table = "wide" in pairs[0,0,0][0]
        cols = "selected absent late_input missed_gate passed skipped out_failed lost late seven in_time groups7 groups79".split()
        if same_table:
            cols += ["delayed","delayed7","delayed8"]
        print("variant",*cols)
        for v in (0,1):
            counts = Counter()
            for pair in pairs.values():
                counts.update(pair[v])
            print(v,*(counts[k] for k in cols))
        for key,low,run in (("seven","floor7","run7"),("in_time","floor","run")):
            wins = sum(x[1][key]>x[0][key] for x in pairs.values())
            gain = sum(shared_gain(pair[0][key],pair[1][key],0 if same_table else extra[k[0]])
                       for k,pair in pairs.items())
            extremes = [(min(x[v][low] for x in pairs.values()),max(x[v][run] for x in pairs.values()))
                        for v in (0,1)]
            print(key,"wins",wins,"common gains >=",gain,"floor/run",*extremes)
        print("prep skip | old/new count, floor, longest run, groups | wins shared-only lower bound")
        for prep in range(2):
            for skip in range(2):
                group = [pairs[prep,skip,t] for t in range(4)]
                for key,low,run,groups in (("seven","floor7","run7","groups7"),
                                           ("in_time","floor","run","groups79")):
                    print(prep,skip,key,end="")
                    for version in (0,1):
                        runs = [pair[version] for pair in group]
                        print(" |",sum(r[key] for r in runs),min(r[low] for r in runs),
                              max(r[run] for r in runs),sum(r[groups] for r in runs),end="")
                    diff = [x[1][key]-x[0][key] for x in group]
                    extra_ids = 0 if same_table else extra[prep]
                    gain = sum(shared_gain(x[0][key],x[1][key],extra_ids) for x in group)
                    print(" |",sum(d>0 for d in diff),gain)


if __name__=="__main__":
    compare(Path(sys.argv[1]),Path(sys.argv[2]),map(Path,sys.argv[3:]))
