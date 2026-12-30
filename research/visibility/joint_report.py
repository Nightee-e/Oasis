"""Verify accounting and reduce eight-second replays. Input may contain a subset of captures."""
import csv
from collections import defaultdict
from math import gcd
from pathlib import Path
import sys

COLUMNS = ("fast trial plan side stride charged fluid_short whole_short lost late queue_drop "
           "done worst streak empty stale worst_stale max_gap").split()
SUM = COLUMNS[5:12]+["empty","stale"]
OUTPUT = ["fast","trial","plan","kind","cases","failed","batches"]+SUM+[
    "worst","streak","worst_stale","max_gap"]
STEPS = [s for s in range(144) if gcd(s,144)==1]
KINDS = {"fixed":[-5],"sync":[-1,-2,-3,-4],"mixed":[0],"shift":STEPS}
JOBS,TICKS,GROUPS = 900000,72000,1250


def require(ok,why):
    if not ok:
        raise ValueError(why)


def read(path):
    data = defaultdict(dict)
    # Windows cmd redirection or PowerShell with UTF-8 output.
    with path.open(encoding="utf-8-sig",newline="") as f:
        reader = csv.DictReader(f)
        require(reader.fieldnames==COLUMNS,"header")
        for row in reader:
            require(None not in row,"extra cells")
            r = {k:int(v) for k,v in row.items()}
            fast,trial,plan,side,stride = (r[k] for k in COLUMNS[:5])
            require(fast in (0,1) and 0<=trial<4 and plan in (2,3),"case")
            require(all(r[k]>=0 for k in COLUMNS[5:]),"negative value")
            misses = JOBS-r["done"]
            require(misses==r["lost"]+r["late"]+r["queue_drop"],"lost batches")
            require(r["fluid_short"]<=r["whole_short"]<=r["charged"],"relaxation")
            require(misses<=r["whole_short"]<=1500*misses,"whole charges")
            require(r["charged"]-r["fluid_short"]<=JOBS*596,"grant")
            require(r["worst"]*GROUPS<=r["done"]<=720*(GROUPS-r["empty"]),"worst")
            require((r["worst"]==0)==bool(r["empty"]),"empty")
            require(r["streak"]<=720-r["worst"] and bool(misses)==bool(r["streak"]),"run")
            require(r["empty"]*TICKS<=r["stale"]<=GROUPS*r["worst_stale"] and
                    r["worst_stale"]<=min(r["stale"],TICKS),"stale")
            require(r["max_gap"]<=TICKS and bool(r["max_gap"])==bool(r["done"]),"gap")
            if stride==-5:
                require(r["charged"]==JOBS*596 and
                        r["fluid_short"]==r["whole_short"]==596*misses,"fixed")
            group = data[fast,trial]
            key = plan,side,stride
            require(key not in group,"duplicate case")
            group[key] = r
    require(data,"no results")
    return data


def summary(data):
    fees = {}
    for (fast,trial),group in sorted(data.items()):
        require(len(group)==214,"incomplete or unexpected cases")
        require(len({(r["lost"],r["late"]) for r in group.values()})==1,"input changed")
        for plan in (2,3):
            for kind,steps in KINDS.items():
                rows = []
                failed = set()
                for stride in steps:
                    for side in range(1 if kind=="fixed" else 2):
                        key = plan,side,stride
                        require(key in group,"missing case")
                        r = group[key]
                        k = side,min(0,stride)
                        require(r["charged"]==fees.setdefault(k,r["charged"]),"fee changed")
                        if r["done"]!=JOBS:
                            failed.add(stride)
                        rows.append(r)
                yield [fast,trial,plan,kind,len(steps),len(failed),JOBS*len(rows),
                       *(sum(r[k] for r in rows) for k in SUM),
                       min(r["worst"] for r in rows),
                       *(max(r[k] for r in rows) for k in ("streak","worst_stale","max_gap"))]


if __name__=="__main__":
    writer = csv.writer(sys.stdout,lineterminator="\n")
    writer.writerow(OUTPUT)
    writer.writerows(summary(read(Path(sys.argv[1]))))
