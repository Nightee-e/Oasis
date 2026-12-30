"""Validate the paired send experiment and summarize the two accounting rules."""
from collections import defaultdict
import csv
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
KEYS="trial side stride prep guard".split()
SUM="selected failed missing late_decode in_time call_fit return_fit both late_call late_return".split()
MAX="empty miss_run decode_gap_ns max_return_lag_ns".split()
FIELDS="stride prep guard lanes jobs".split()+SUM+MAX+["min","worst_clock_p99_ns","clock_extra_miss"]


def check(ok,reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    with path.open(newline="",encoding="utf-8-sig") as f:
        return [{k:int(v) for k,v in row.items()} for row in csv.DictReader(f)]


def keys(live):
    for trial in range(4):
        for side in range(2):
            for stride in range(-4,1):
                if live and (side!=1 or stride not in (-2,0)):
                    continue
                for k in range(4):
                    prep,guard=[(0,0),(0,1),(1,1),(1,0)][(trial+k)%4]
                    key=(trial,side,stride,prep,guard)
                    if live:
                        for lane in ((1,2) if trial%2==0 else (2,1)):
                            yield (*key,lane)
                    else:
                        yield key


def index(rows,live):
    names=KEYS+(["lanes"] if live else [])
    ids=[tuple(r[k] for k in names) for r in rows]
    check(ids==list(keys(live)),"trial order")
    for r in rows:
        check(min(r[k] for k in r if k!="stride")>=0,"negative")
        check(r["late"]==r["lost"]==0,"arrival gates")
    return dict(zip(ids,rows))


def summarize(clock,udp):
    timings=index(clock,False)
    trials=index(udp,True)
    for r in timings.values():
        check(r["ideal_miss"]<=r["miss"]<=900000,"paid capacity")
        check(r["p50_ns"]<=r["p99_ns"]<=r["p999_ns"]<=r["max_ns"],"quantiles")
        check(r["cut"]<=r["delayed"]<=r["busy"]<=72000,"busy ticks")
        check(r["run"]>=r["ideal_run"] and r["min"]<=r["ideal_min"],"delivery")
    groups=defaultdict(list)
    for (*key,lane),r in trials.items():
        t=timings[tuple(key)]
        count=r["selected"]
        check(count+t["ideal_miss"]==900000,"selection changed")
        check(count==sum(r[x] for x in ("failed","missing","late_decode","in_time")),"decode")
        check(max(0,r["return_fit"]+r["in_time"]-count)<=r["both"]<=r["in_time"],"intersection")
        check(r["both"]<=r["return_fit"]<=r["call_fit"]<=count-r["failed"],"slot cost")
        check(r["late_call"]<=r["late_return"]<=count-r["failed"],"return time")
        check(r["late_call"]<=r["late_decode"]+r["missing"],"receipt order")
        check((r["min"]==0)==bool(r["empty"]),"empty groups")
        check(1250*r["min"]<=r["in_time"]<=1249*720+r["min"],"minimum")
        check(r["miss_run"]<=720-r["min"],"gap")
        groups[r["stride"],r["prep"],r["guard"],lane].append((r,t))
    for condition,pairs in sorted(groups.items()):
        check(len(pairs)==4,"paired runs")
        yield [*condition,3600000,*(sum(r[k] for r,_ in pairs) for k in SUM),
               *(max(r[k] for r,_ in pairs) for k in MAX),min(r["min"] for r,_ in pairs),
               max(t["p99_ns"] for _,t in pairs),sum(t["miss"]-t["ideal_miss"] for _,t in pairs)]


if __name__=="__main__":
    paths=([Path(x) for x in sys.argv[1:]] if len(sys.argv)>1 else
           [HERE/"exit-clock-mac.csv",HERE/"exit-udp-mac.csv"])
    out=csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(FIELDS)
    out.writerows(summarize(*(read(path) for path in paths)))
