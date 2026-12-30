"""Audit the 32 cold-start runs of joint_port --calendar-udp, per machine."""
from collections import Counter
from csv import DictReader
from itertools import product
from pathlib import Path
import sys


def summarize(path):
    with path.open(encoding="ascii",newline="") as f:
        rows = [{k:int(v) for k,v in r.items()} for r in DictReader(f)]
    runs = {}
    for r in rows:
        key = tuple(r[k] for k in ("trial","prep","lead","lanes"))
        assert key not in runs and min(r.values())>=0
        runs[key] = r
        n = r["selected"]
        assert n == 4*(104998 if r["prep"] else 105955)
        assert sum(r[x] for x in ("failed","missing","late","in_time")) == n
        assert r["ret_ready"]<=r["call_ready"]<=n-r["failed"]
        assert r["before"]<=r["in_time"]
        assert r["ret_ready"]+r["in_time"]-n <= r["both"] <= min(r["ret_ready"],r["in_time"])
        assert max(r["full"],r["plus50"])<=r["priced"]<=r["both"]
        assert r["priced_min"]<=r["min"]<=360 and r["run"]<=r["priced_run"]<=360
        for prefix,total in (("","in_time"),("priced_","priced")):
            low,run = r[prefix+"min"],r[prefix+"run"]
            assert 1250*low<=r[total]<=1249*360+low
            assert low+run<=360 and 360-low<=(low+1)*run
    assert len(runs)==32
    print("prep lead lanes selected decode% return% priced% full% plus50% priced/all% min run priced_min priced_run")
    for case in product(range(2),range(2),(1,2)):
        group = [runs[(t,*case)] for t in range(4)]
        c = Counter()
        for row in group:
            c.update(row)
        print(*case,c["selected"],*(f"{c[k]/c['selected']*100:.3f}" for k in
              ("in_time","ret_ready","priced","full","plus50")),f"{100*c['priced']/(4*450000):.3f}",
              *(op(r[k] for r in group) for k,op in (("min",min),("run",max),
                ("priced_min",min),("priced_run",max))))


if __name__=="__main__":
    summarize(Path(sys.argv[1]))
