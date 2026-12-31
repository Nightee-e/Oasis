"""Count real and relabeled positions separately in the guarded pairs."""
from collections import Counter
from pathlib import Path
import sys

import nested_pairs as n

check = n.check
EXTRA = ("usable possible input_cover released_cover s0 s1 s2 s3 covered steady alternate alt_steady "
         "over192 over1us over10us max_wait_ns w_group w_first w_unselected w_absent w_late_input "
         "w_gate w_skipped w_failed w_late_call w_lost w_late_decode w_timely "
         "gain_cover drop_cover gain_slot drop_slot").split()
CAP = ((331,341),(368,380))
ACCESS = "only only_usable only_ok common_ok common_coverage common_steady".split()
PARTIAL = ((172,170),(182,187))
COMMON = ((166,166),(179,181))


def read(path):
    with path.open(encoding="ascii") as f:
        mixed = ",only," in f.readline()
    extra = EXTRA[:-4]+ACCESS+EXTRA[-4:] if mixed else EXTRA
    return n.base["read"](path,n.FIELDS+n.GUARD+extra)


def permission(r,gate,m):
    cap = COMMON[gate][m]
    check(r["only"]==4*(14,18)[gate] and r["only_usable"]==4*((7,7),(9,10))[gate][m],
          "exclusive positions")
    check(r["only_ok"]<=r["only_usable"] and r["common_ok"]<=4*(193,228)[gate]
          and r["only_ok"]+r["common_ok"]==r["extra8"],"exclusive deliveries")
    check(r["common_coverage"]<=min(4*cap,r["common_ok"]) and
          r["common_coverage"]-3*cap<=r["common_steady"]<=r["common_coverage"]//4,
          "shared coverage")
    check(0<=r["covered"]-r["common_coverage"]<=r["only_ok"] and
          0<=r["steady"]-r["common_steady"]<=r["covered"]-r["common_coverage"],
          "marginal coverage")


def verify(r,old):
    gate,m = r["prep"],r["mode"]
    mixed = "only" in r
    if mixed:
        permission(r,gate,m)
        cap,alt = PARTIAL[gate][m],COMMON[gate][1-m]
        usable = 4*((200,200),(237,238))[gate][m]
    else:
        cap,alt = CAP[gate][m],CAP[gate][1-m]
        usable = 4*(600,747)[gate]
    check(r["usable"]==usable and r["possible"]==4*cap,"capacity")
    check(r["admitted_extra"]<=r["usable"] and r["extra8"]<=r["admitted_extra"],"release")
    check(r["possible"]>=r["input_cover"]>=r["released_cover"]>=r["covered"],"coverage stages")
    check(r["released_cover"]<=r["admitted_extra"],"released groups")
    seconds = [r["s"+str(i)] for i in range(4)]
    check(max(seconds)<=cap and sum(seconds)==r["covered"]<=r["extra8"],"seconds")
    check(r["covered"]-3*cap<=r["steady"]<=min(seconds),"all seconds")
    check(r["alternate"]<=min(4*alt,r.get("common_ok",r["extra8"])) and
          r["alternate"]-3*alt<=r["alt_steady"]<=r["alternate"]//4,"relabel")
    targets = (("244",((2,2),(1,2))),("246",((0,1),(1,2))))
    if mixed:
        targets = (("244",((1,1),(0,1))),("246",((0,0),(1,1))))
    for g,limit in targets:
        check(r["extra"+g]<=4*limit[gate][m],"protected target")
    admitted = r["required"]-r["absent"]-r["late_input"]-r["missed_gate"]
    check(r["over10us"]<=r["over1us"]<=r["over192"]<=admitted,"wait counts")
    check(r["max_wait_ns"]<=111112 and all((r[k]>0)==(r["max_wait_ns"]>t)
          for k,t in (("over192",192),("over1us",1000),("over10us",10000))),"wait maximum")
    check(r["w_group"]<1250 and r["w_first"]<=270 and r["w_timely"]==r["floor8"],"worst window")
    bins = [r[k] for k in EXTRA[18:28]]
    limits = [10+gate,r["absent"],r["late_input"],r["missed_gate"],r["skipped"],
              r["failed"],0,r["lost"],r["late"],r["main8"]]
    check(sum(bins)==90 and all(x<=y for x,y in zip(bins,limits)),"window bins")
    slot = ("common_ok","slot",4*(193,228)[gate]) if mixed else ("extra8","slot",usable)
    for key,name,size in (("covered","cover",5000),slot):
        gain,drop = r["gain_"+name],r["drop_"+name]
        check(old[key]+gain==r[key]+drop and gain<=size-old[key] and drop<=old[key]
              and (m or not (gain or drop)),"paired positions")


def audit(rows):
    pairs = n.audit(rows)
    for pair in pairs.values():
        for r in pair.values():
            verify(r,pair[0])
    return pairs


def report(path):
    pairs = audit(read(path))
    print(path)
    fields = ("possible input_cover released_cover covered steady alternate alt_steady "
              "extra8 extra244 extra246 groups8 total_groups main8 gain_cover drop_cover "
              "gain_slot drop_slot over192 over1us over10us").split()
    if "only" in pairs[0,0][0]:
        fields += ACCESS
    print("gate mode",*fields,"max_wait_ns min_floor max_run")
    for gate in (0,1):
        sample = [pairs[t,gate] for t in range(6)]
        for m in (0,1):
            part = [pair[m] for pair in sample]
            s = sum((Counter(r) for r in part),Counter())
            print(gate,m,*(s[k] for k in fields),max(r["max_wait_ns"] for r in part),
                  min(r["floor8"] for r in part),max(r["run8"] for r in part))
        for key in ("covered","steady","extra8","groups8"):
            print(key,"changes",*[p[1][key]-p[0][key] for p in sample])
        own = "common_coverage" if "only" in sample[0][0] else "covered"
        print("fixed positions",*[p[0]["alternate"]-p[0][own] for p in sample],
              *[p[1][own]-p[1]["alternate"] for p in sample])
    for m in (0,1):
        r = min((p[m] for p in pairs.values()),key=lambda x:x["floor8"])
        print("worst trial prep mode group first bins",*(r[k] for k in n.FIELDS[:3]+EXTRA[16:28]))


if __name__=="__main__":
    for path in sys.argv[1:]:
        report(Path(path))
