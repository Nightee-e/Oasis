"""Paired one- and two-socket trials using the same nominal 10,000 poses."""
from pathlib import Path
from runpy import run_path
from struct import iter_unpack
import csv
import sys

ROOT = Path(__file__).resolve().parent
win = run_path(str(ROOT/"frame_windows.py"))
tables,mac,check = win["tables"],win["mac"],win["check"]
K = mac["K"]
FIELDS = ("trial hz lanes failed bad duplicate elapsed_ns cpu_ns received by_call by_plan "
          "late_call ready_1ms early late worst streak even odd max_ns").split()


def compute(row,raw):
    hz = row["hz"]
    check(len(raw)==24*K*hz,"length")
    first,last,_ = tables(hz)
    ok = []
    received = failed = by_call = by_plan = late_call = ready = early = 0
    slow = -1
    for i,(call,done,seen) in enumerate(iter_unpack("<QQQ",raw)):
        t,start,_,d = first[i]
        check(t<=call and ((not done and not seen) or done>=call),"send")
        failed += not done
        ok.append(0<seen*d<=last[i][1])
        if seen:
            check(seen>=call,"receive")
            received += 1
            by_call += seen-call<=8_000_000
            by_plan += seen-t<=8_000_000
            late_call += call-t>8_000_000
            ready += seen-t<=1_000_000
            early += seen*d<=start
            slow = max(slow,seen-t)
    check(failed==row["failed"],"send failures")
    hits,worst,streak,_ = mac["stats"](ok)
    return dict(row,received=received,by_call=by_call,by_plan=by_plan,late_call=late_call,
                ready_1ms=ready,early=early,late=hits,worst=worst,streak=streak,
                even=sum(ok[::2]),odd=sum(ok[1::2]),max_ns=slow)


def audit(data):
    order = [(i,h,1 if w==102 else 2) for i,h,w in mac["design"]()]
    check([(r["trial"],r["hz"],r["lanes"]) for r in data]==order,"trial order")
    for r in data:
        check(list(r)==FIELDS and all(type(v)==int for v in r.values()),"schema")
        h = r["hz"]
        check(0<=r["ready_1ms"]<=r["early"]<=r["late"]<=r["by_plan"]<=
              r["by_call"]<=r["received"]<=h*K-r["failed"]<=h*K,"counts")
        check(0<=r["late_call"]<=r["received"]-r["by_plan"],"sender")
        check(r["late"]==r["even"]+r["odd"],"split")
        check(0<=r["worst"]<=h and 0<=r["streak"]<=h-r["worst"],"worst group")
        check(all(K//2*r["worst"]<=r[k]<=K//2*h for k in ("even","odd")),"parity")
        check(r["late"]<=(K-1)*h+r["worst"],"group sum")


if __name__=="__main__":
    if sys.argv[1:]:
        path = Path(sys.argv[1])
        data = [compute(r,(path/'{trial}-{hz}-{lanes}.bin'.format(**r)).read_bytes())
                for r in mac["rows"](path/"summary.csv")]
        audit(data)
        out = csv.DictWriter(sys.stdout,fieldnames=FIELDS,lineterminator="\n")
        out.writeheader()
        out.writerows(data)
    else:
        data = mac["rows"](ROOT/"frame-lanes.csv")
        audit(data)
        for h in (60,90):
            for lanes in (1,2):
                g = [r for r in data if (r["hz"],r["lanes"])==(h,lanes)]
                print(h,lanes,{k:sum(r[k] for r in g) for k in
                      "cpu_ns received by_call by_plan late_call ready_1ms early late even odd".split()},
                      "worst",min(r["worst"] for r in g),"streak",max(r["streak"] for r in g),
                      "max_ns",max(r["max_ns"] for r in g))
