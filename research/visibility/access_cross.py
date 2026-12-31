"""Separate equal physical positions from additions under the same mixed ID mask."""
from pathlib import Path
import csv
import sys


def check(flag):
    if not flag:
        raise ValueError("inconsistent mixed observations")


def read(path):
    with Path(path).open(newline="",encoding="utf-8-sig") as stream:
        return [{k:int(v) for k,v in row.items()} for row in csv.DictReader(stream)]


def audit(rows):
    pairs = {}
    check(len(rows)==24)
    for i,r in enumerate(rows):
        t,p = i//4,(i//4+i//2)%2
        v = (t+p+i)%2
        check((t,p,v)==(r["trial"],r["prep"],r["mode"]))
        check(min(r.values())>=0 and r["pushed"]==r["extra7"]==0)
        check(r["optional"]==[900,1048][p])
        check(r["only"]==[56,72][p])
        check(r["only_usable"]==[[28,28],[36,40]][p][v])
        check(r["usable"]==[772,912][p]+r["only_usable"])
        check(r["possible"]==[[688,680],[728,748]][p][v])
        check(r["only_ok"]<=r["only_usable"] and r["common_ok"]<=[772,912][p])
        check(r["only_ok"]+r["common_ok"]==r["extra8"]<=r["admitted_extra"]<=r["usable"])
        check(r["extra244"]<=4*[[1,1],[0,1]][p][v] and r["extra246"]<=4*p)
        check(r["covered"]==sum(r[f"s{j}"] for j in range(4)))
        check(r["possible"]>=r["input_cover"]>=r["released_cover"]>=r["covered"])
        check(r["steady"]<=min(r[f"s{j}"] for j in range(4)))
        for a,b in (("covered","common_coverage"),("steady","common_steady")):
            check(0<=r[a]-r[b]<=r["only_ok"])
        check(r["common_coverage"]<=min(r["common_ok"],[[664,664],[716,724]][p][v]))
        check(r["alternate"]<=min(r["common_ok"],[[664,664],[716,724]][p][1-v]))
        check(4*r["alt_steady"]<=r["alternate"] and 4*r["common_steady"]<=r["common_coverage"])
        check(r["main8"]+sum(r[k] for k in "absent late_input missed_gate skipped failed lost late".split())==r["required"])
        check(r["w_timely"]==r["floor8"])
        pairs.setdefault((p,t),{})[v] = r
    for pair in pairs.values():
        a,b = pair[0],pair[1]
        for key,tag in (("covered","_cover"),("common_ok","_slot"),("main8","8"),
                        ("main7","7"),("groups8","_groups")):
            check(a[key]+b["gain"+tag]==b[key]+b["drop"+tag])
    return pairs


def score(before,after,kind):
    common,alt = (("common_coverage","alternate") if kind=="covered"
                  else ("common_steady","alt_steady"))
    a,b = before[common],before[alt]
    c,d = after[alt],after[common]
    old = before[kind]-a
    new = after[kind]-d
    delta = after[kind]-before[kind]
    for change in (c-a,d-b):
        check(-after["drop_slot"]<=change<=after["gain_slot"])
    check(delta==b-a+d-b+new-old==c-a+d-c+new-old)
    return (before[kind],after[kind],delta,b-a,d-c,c-a,d-b,old,new)


FIELDS = ("gate metric old new delta label_before label_after positions_before positions_after "
          "unique_old unique_new wins ties losses").split()


def report(rows):
    pairs = audit(rows)
    for p,gate in enumerate(("original","early")):
        for kind in ("covered","steady"):
            scores = [score(pairs[p,t][0],pairs[p,t][1],kind) for t in range(6)]
            vals = list(zip(*scores))
            yield (gate,kind,*map(sum,vals),sum(x>0 for x in vals[2]),vals[2].count(0),
                   sum(x<0 for x in vals[2]))


if __name__=="__main__":
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(FIELDS)
    out.writerows(report(read(sys.argv[1])))
