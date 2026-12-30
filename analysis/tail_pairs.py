"""Compare the 7 ms and 8 ms outcomes on the same two-hop sends."""
from pathlib import Path
from runpy import run_path
import sys

SRC = Path(__file__).resolve().parents[1]/"research"/"visibility"
base = run_path(str(SRC/"serial_pairs.py"))
check = base["check"]
fields = "trial spread prep skip seven min7 run7 floor7 groups7 expired skipped".split()+base["FIELDS"][3:]


def read(path):
    return base["read"](path,fields)


def audit(rows):
    check(len(rows)==32,"incomplete")
    pairs = {}
    for i,r in enumerate(rows):
        trial = i//8
        prep = (trial+i//4)%2
        skip = (trial//2+i//2)%2
        spread = (trial+trial//2+prep+skip+i)%2
        check(tuple(r[k] for k in fields[:4])==(trial,spread,prep,skip),"pair order")
        check(r["lanes"]==2 and r["skipped"]==skip*r["expired"],"policy")
        check(r["expired"]<=r["passed"]-r["in_time"],"expired")
        base["verify"](r,prep,spread)
        base["quality"](r["seven"],r["min7"],r["run7"],r["floor7"],r["groups7"])
        check(r["seven"]<=r["slack500"] and r["min7"]<=r["min"] and r["run7"]>=r["run"]
              and r["floor7"]<=r["floor"] and r["groups7"]<=r["groups79"],"non-nested")
        pairs.setdefault((prep,skip,trial),{})[spread] = r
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
                    gain = sum(shared_gain(x[0][key],x[1][key],extra[prep]) for x in group)
                    print(" |",sum(d>0 for d in diff),gain)


if __name__=="__main__":
    compare(Path(sys.argv[1]),Path(sys.argv[2]),map(Path,sys.argv[3:]))
