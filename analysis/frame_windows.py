"""Reassign the same service opportunities to earlier samples, without moving public work."""
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path
from runpy import run_path
from struct import iter_unpack
import csv
import json
import sys

ROOT = Path(__file__).resolve().parent
mac = run_path(str(ROOT.parent/"research"/"visibility"/"frame_replay.py"))
elastic,check = mac["elastic"],mac["check"]
MS,SEC,K = 10**6,10**9,mac["K"]
FIELDS = "trial hz size shift min_start_ns max_finish_ns early early_worst late late_worst streak".split()


@lru_cache(None)
def charge():
    fees = []
    for name in ("fast","limited","ninety"):
        for line in (ROOT/f"stream-{name}.jsonl").read_text().splitlines():
            row = json.loads(line)
            if row["case"]==1 and row["stream"]:
                n = row["hz"]*8//5
                fees.extend((sum(b)+n-1)//n for b in row["wire"]["bins"])
    check(len(fees)==24,"charge coverage")
    return max(fees)


@lru_cache(None)
def tables(hz):
    size,budget = charge(),1250000//hz
    jobs = elastic["plan"](hz,budget,size)
    early = elastic["times"](hz,budget,size,jobs)
    den = early[0][3]
    ends = [b for _,_,b,d in early if d==den]
    check(len(ends)==hz*K and ends==sorted(ends) and ends[-1]<ends[0]+SEC*den,"clock")
    ends += [b+SEC*den for b in ends]
    shift = min(bisect_right(ends,(t+8*MS)*den)-1-i for i,(t,*_) in enumerate(early))
    check(0<=shift<len(early),"rotation")
    late = []
    for i,(t,start,_,_) in enumerate(early):
        lap,k = divmod(i+shift,len(early))
        _,a,b,_ = early[k]
        a += lap*SEC*den
        b += lap*SEC*den
        check((t+MS)*den<=start<=a<b<=(t+8*MS)*den,"reservation")
        late.append((t,a,b,den))
    return early,late,shift


def calendar(hz):
    _,late,shift = tables(hz)
    return [charge(),shift,min(a//d-t for t,a,_,d in late),
            max((b+d-1)//d-t for t,_,b,d in late)]


def replay(folder,row):
    trial,hz = row["trial"],row["hz"]
    raw = (folder/f"{trial}-{hz}-50.bin").read_bytes()
    check(len(raw)==24*K*hz,"trace length")
    early,late,_ = tables(hz)
    seen = [s for _,_,s in iter_unpack("<QQQ",raw)]
    def hits(table):
        return mac["stats"]([0<s*d<=a for s,(_,a,_,d) in zip(seen,table)])
    return [trial,hz,*calendar(hz),*hits(early)[:2],*hits(late)[:3]]


def audit(data,service):
    mac["audit"](data)
    expected = [r for r in data if r["width"]==50]
    check(len(service)==len(expected),"row count")
    for r,s in zip(expected,service):
        h = r["hz"]
        check(list(s)==FIELDS and list(s.values())[:6]==[r["trial"],h,*calendar(h)],"schedule")
        check(r["ready_1ms"]<=s["early"]<=s["late"]<=r["by_plan"],"hits")
        check(0<=s["early_worst"]<=s["late_worst"]<=r["worst"],"worst")
        check(r["local_streak"]<=s["streak"]<=h-s["late_worst"],"streak")
        for name in ("early","late"):
            w = s[name+"_worst"]
            check(w*K<=s[name]<=(K-1)*h+w,"total")


if __name__=="__main__":
    if sys.argv[1:]:
        path = Path(sys.argv[1])
        data = [dict(zip(mac["FIELDS"],mac["replay"](path,r)))
                for r in mac["rows"](path/"summary.csv")]
        service = [dict(zip(FIELDS,replay(path,r))) for r in data if r["width"]==50]
        audit(data,service)
        out = csv.DictWriter(sys.stdout,fieldnames=FIELDS,lineterminator="\n")
        out.writeheader()
        out.writerows(service)
    else:
        data = mac["rows"](ROOT/"frame-udp-windows.csv")
        service = mac["rows"](ROOT/"frame-service.csv")
        audit(data,service)
        for h in (60,90):
            group = [s for s in service if s["hz"]==h]
            print(h,calendar(h),"early/late",sum(s["early"] for s in group),
                  sum(s["late"] for s in group),"worst",min(s["late_worst"] for s in group),
                  "streak",max(s["streak"] for s in group))
