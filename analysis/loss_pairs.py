"""Check the two deadline reserves and the first failed stage of each group."""
from collections import Counter
from pathlib import Path
import sys

import tail_pairs as tail

check = tail.check
STAGES = "selected79 input79 gate79 sent79 final79".split()
BINS = ("w_unselected w_absent w_late_input w_gate w_skipped w_failed w_late_call "
        "w_lost w_late_decode w_timely").split()
FIELDS = ["trial","half","prep","skip",*STAGES,"w_group","w_first",*BINS,*tail.fields[4:]]


def read(path):
    return tail.base["read"](path,FIELDS)


def audit(rows):
    pairs = tail.audit(rows)
    for r in rows:
        stages = [r[k] for k in STAGES]
        check(stages==sorted(stages,reverse=True) and stages[0]==1250
              and stages[-1]==r["groups79"],"stage counts")
        check((stages[2]==1250)==(r["gate_floor"]>=79),"gate threshold")
        check(r["w_group"]<1250 and r["w_first"]<=270,"window address")
        bins = [r[k] for k in BINS]
        check(sum(bins)==90 and bins[-1]==r["floor"],"worst window")
        caps = [450000-r["selected"],r["absent"],r["late_input"],r["missed_gate"],
                r["skipped"],r["out_failed"],r["expired"]-r["skipped"],
                r["lost"],r["late"],r["in_time"]]
        check(all(n<=cap for n,cap in zip(bins,caps)),"stage limit")
        check(sum(bins[4:])>=r["gate_floor"],"gate window")
        for n,start in zip(stages,(1,3,4,7,9)):
            check(n<1250 or sum(bins[start:])>=79,"passing window")
    return pairs


def bookings(root):
    schedule = tail.run_path(str(tail.SRC/"shared_schedule.py"))
    result = {}
    for half,folder in enumerate(("spread-1000","spread-500")):
        for prep,gate in enumerate(("original","early")):
            ids,_,_ = tail.selection(schedule,root/folder,gate)
            counts = Counter(i%1250 for i in ids)
            check(len(counts)==1250 and min(counts.values())==(84 if half else 80-prep),"bookings")
            result[half,prep] = counts
    return result


def verify_booking(r,counts):
    # The schedule repeats every 90 generations, including across a second boundary.
    check(counts[r["w_group"]]+r["w_unselected"]==90,"worst group bookings")


def report(path,tables):
    rows = read(path)
    pairs = audit(rows)
    if tables:
        for r in rows:
            counts = tables[r["half"],r["prep"]]
            check(4*sum(counts.values())==r["selected"],"booking total")
            verify_booking(r,counts)
        print(len(rows),"worst windows checked against calendars")
    print(path)
    totals = ["selected","seven","slack500","in_time","groups7",*STAGES]
    print("us",*totals,"floor7/run7 floor/run")
    for v in (0,1):
        part = [p[v] for p in pairs.values()]
        s = Counter()
        for r in part:
            s.update(r)
        print(1000-500*v,*(s[k] for k in totals),
              *(f"{min(r['floor'+k] for r in part)}/{max(r['run'+k] for r in part)}" for k in ("7","")))
        worst = min(part,key=lambda r:r["floor"])
        print("worst trial prep skip group first and bins",*(worst[k] for k in
              ["trial","prep","skip","w_group","w_first",*BINS]))
    for k in ("groups79","groups7","in_time","slack500","seven"):
        d = [p[1][k]-p[0][k] for p in pairs.values()]
        print(k,"500 wins/ties/losses",sum(x>0 for x in d),d.count(0),sum(x<0 for x in d))
    for prep in (0,1):
        for skip in (0,1):
            print("prep/skip",prep,skip,"groups79 by trial",
                  *[tuple(pairs[prep,skip,t][v]["groups79"] for v in (0,1)) for t in range(4)])


if __name__=="__main__":
    paths = list(map(Path,sys.argv[1:]))
    tables = bookings(paths.pop(0)) if paths and paths[0].is_dir() else None
    for path in paths:
        report(path,tables)
