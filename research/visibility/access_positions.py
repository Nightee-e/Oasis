"""Intersect activated physical slots, using four seconds of absolute nominal IDs."""
from collections import Counter
from pathlib import Path
from runpy import run_path
import csv
import sys

q = run_path(str(Path(__file__).with_name("optional_spacing.py")))
m,B,K,NS,BYTE,check = (q[k] for k in ("m","B","K","NS","BYTE","check"))


def slots(root,gate):
    counts = (root/"slots.bin").read_bytes()
    starts = m["m"]["clock"](counts,list(map(int,(root/"carry.txt").read_text().split())))
    raw = (root/(gate+"-rotated.bin")).read_bytes()
    plan = m["ids"](raw,starts,counts,(root/(gate+"-rotated-bounds.bin")).read_bytes())
    seen = set()
    protected = {}
    boundary = 10**30
    for lap in reversed(range(5)):
        for i in reversed(range(len(plan))):
            if plan[i]<0:
                continue
            x = starts[i]+lap*9000*B
            t,g = x//B,plan[i]%K
            n = t-(t-m["PHASE"][g])%100
            if not 0<=n<36000:
                continue
            key = (g,n//100)
            if t-n<54:
                boundary = (100*B+x)*BYTE
            elif q["mixed"](*key):
                check(key not in seen,"duplicate")
                seen.add(key)
                lo = -(-(100*B+x+m["FEE"])*BYTE//NS)
                protected[x] = key,lo*NS<=boundary
    return protected


def hits(records,positions):
    return Counter((g,c//90) for i in positions for (g,c),ok in (records[i],) if ok)


FIELDS = ("gate table active common changed only usable_common usable_only common_coverage "
          "only_coverage overlap covered").split()


def report(src,dst):
    for gate in ("early","original"):
        a,b = [slots(p,gate) for p in (src,dst)]
        check({k for k,v in a.values()}=={k for k,v in b.values()},"ID mismatch")
        common = a.keys()&b.keys()
        check(all(a[i][1]==b[i][1] for i in common),"physical guard mismatch")
        changed = sum(a[i][0]!=b[i][0] for i in common)
        for name,rows in (("repaired",a),("fair",b)):
            only = rows.keys()-common
            x,y = hits(rows,common),hits(rows,only)
            yield (gate,name,len(rows),len(common),changed,len(only),sum(x.values()),sum(y.values()),
                   len(x),len(y),len(x.keys()&y.keys()),len(x.keys()|y.keys()))


if __name__=="__main__":
    w = csv.writer(sys.stdout,lineterminator="\n")
    w.writerow(FIELDS)
    w.writerows(report(*map(Path,sys.argv[1:])))
