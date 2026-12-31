"""Audit the paired labels on fixed successful positions separately from timing."""
from collections import Counter
from pathlib import Path
import csv
import sys


def check(x):
    if not x:
        raise ValueError("inconsistent coverage observation")


def verify(rows):
    check(len(rows)==24)
    by = {(r["trial"],r["prep"],r["mode"]):r for r in rows}
    check(len(by)==24)
    for i,r in enumerate(rows):
        t,p = i//4,(i//4+i//2)%2
        v = (t+p+i)%2
        check(by[t,p,v]==r and min(r.values())>=0)
        a = by[t,p,0]
        cover = [[331,341],[368,380]][p][v]
        other = [[341,331],[380,368]][p][v]
        check(r["required"]==4*[107430,106932][p] and r["optional"]==4*[686,838][p])
        stages = "absent late_input missed_gate skipped failed lost late main8".split()
        check(r["required"]==sum(r[x] for x in stages))
        check(r["usable"]==4*[600,747][p] and r["possible"]==4*cover)
        check(r["possible"]>=r["input_cover"]>=r["released_cover"]>=r["covered"])
        check(r["covered"]<=r["extra8"]<=r["admitted_extra"]<=r["usable"])
        check(r["extra7"]==r["pushed"]==0 and r["main7"]<=r["main8"])
        check(r["extra244"]<=4*[[2,2],[1,2]][p][v] and r["extra246"]<=4*[[0,1],[1,2]][p][v])
        check(r["covered"]==sum(r[f"s{j}"] for j in range(4)))
        check(all(r["steady"]<=r[f"s{j}"]<=cover for j in range(4)))
        check(cover-r["steady"]<=r["possible"]-r["covered"])
        check(4*r["alt_steady"]<=r["alternate"]<=min(r["extra8"],4*other))
        check(other-r["alt_steady"]<=4*other-r["alternate"])
        check(r["over10us"]<=r["over1us"]<=r["over192"]<=r["required"]-sum(r[x] for x in stages[:3]))
        for field,limit in [("over192",192),("over1us",1000),("over10us",10000)]:
            check(bool(r[field])==(r["max_wait_ns"]>limit))
        check(r["w_timely"]==r["floor8"] and r["w_first"]<=270 and r["w_group"]<1250)
        check(sum(n for k,n in r.items() if k.startswith("w_") and k not in ("w_first","w_group"))==90)
        for key,suffix in [("main7","7"),("main8","8"),("groups8","_groups"),
                            ("covered","_cover"),("extra8","_slot")]:
            check(r[key]+r["drop"+suffix]==a[key]+r["gain"+suffix])
            if not v:
                check(r["gain"+suffix]==r["drop"+suffix]==0)
    return [(by[t,p,0],by[t,p,1]) for t in range(6) for p in range(2)]


def decompose(pairs,key,alt):
    for x,y in pairs:
        a,b,c,d = x[key],x[alt],y[alt],y[key]
        yield d-a,b-a,d-c,c-a,d-b


def report(rows):
    pairs = verify(rows)
    for field,alt in (("covered","alternate"),("steady","alt_steady")):
        for prep,gate in ((0,"original"),(1,"early"),(None,"both")):
            sample = [(a,b) for a,b in pairs if prep is None or a["prep"]==prep]
            cols = list(zip(*decompose(sample,field,alt)))
            for j,(_,y) in enumerate(sample):
                # If labels are fixed, only gained or lost positions matter.
                for direction in cols[3:]:
                    check(-y["drop_slot"]<=direction[j]<=y["gain_slot"])
                if field=="steady":
                    check(-y["drop_cover"]<=cols[0][j]<=y["gain_cover"])
            total = [sum(col) for col in cols]
            diff,r1,r2,t1,t2 = total
            check(diff==r1+t2==r2+t1)
            observed = [sum(row[k][field] for row in sample) for k in (0,1)]
            yield (gate,field,*observed,diff,r1,r2,t1,t2,r1+r2,t1+t2,
                   *(sum(v>0 for v in col) for col in cols[:3]))


FIELDS = ("gate metric repaired fair difference label_before label_after slots_before slots_after "
          "twice_label twice_slots wins wins_label_before wins_label_after").split()


def read(path):
    with Path(path).open(newline="",encoding="utf-8-sig") as f:
        return [{k:int(n) for k,n in r.items()} for r in csv.DictReader(f)]


if __name__=="__main__":
    writer = csv.writer(sys.stdout,lineterminator="\n")
    writer.writerow(FIELDS)
    writer.writerows(report(read(sys.argv[1])))
