"""Verify the published four-wave example with the standard library only.

All indices are per-region-pair. No network action and no authority to transmit.
"""
from collections import Counter
import csv
from pathlib import Path

HERE=Path(__file__).resolve().parent
FIELDS=["job","mode","old_pool","old_slot","new_pool","new_slot","wave"]
PRICE={"D":26,"T":21}


def require(value,detail):
    if not value:
        raise ValueError(detail)


def load(path):
    with Path(path).open(encoding="ascii", newline="") as stream:
        rows=csv.reader(stream)
        require(next(rows,None)==FIELDS,"seat format")
        return [(int(i),m,int(p),int(h),int(b),int(j),int(w)) for i,m,p,h,b,j,w in rows]


def verify(rows,steps):
    """Five pools of 250 places each. First 200 positions per pool are eligible."""
    require(type(steps) is int and 1<=steps<=128,"step count")
    require(len(rows)<=1250,"too many jobs")
    require([r[0] for r in rows]==list(range(len(rows))),"job identity")
    require(sum(r[1]=="D" for r in rows)==100,"protected count")
    old=set()
    normal=Counter()
    extra=[Counter() for _ in range(5)]
    occupied=[set() for _ in range(5)]
    overlap=Counter()
    for _,mode,p,h,b,j,w in rows:
        require(mode in PRICE,"service")
        require(p!=b and min(p,b)>=0 and max(p,b)<5,"retiring domain")
        require(0<=h<200 and 0<=j<200,"ineligible endpoint")
        require(0<=w<steps,"wave")
        require((p,h) not in old,"duplicate primary")
        require((b,j) not in occupied[p],"simultaneous backup collision")
        old.add((p,h))
        occupied[p].add((b,j))
        normal[p]+=PRICE[mode]
        extra[p][b]+=PRICE[mode]
        overlap[p,w]+=PRICE[mode]
    for f in range(5):
        require(old.isdisjoint(occupied[f]),"occupied backup")
        for b in range(5):
            require(normal[b]+extra[f][b]+250*24<=9750,"pool capacity")
    # All prior waves are complete, all later waves are still on their primaries.
    # The current wave may have any subset of its old and new endpoints live.
    steady=sum(normal.values())
    peak=max(overlap.values())
    require(steady+peak+1250*24<=42750,"shared trunk")
    return steady,peak


def exclude_next(n,steps,cut):
    """An extra T job must violate a necessary inequality in all schedules."""
    t=n-100+1
    room=12750-2600-21*t
    if cut=="bytes":
        # Quantize by whole jobs. For example, 133 KiB/s fits at most
        # 131 KiB/s of 21/26 KiB/s work. Enumerate T first, unlike the solver.
        if room<0:
            return True
        used=max(21*x+26*min(100,(room-21*x)//26)
                 for x in range(min(t,room//21)+1))
        return 2600+21*t>steps*5*used
    if cut=="T":
        return t>steps*5*(room//21)
    if cut=="D":
        return 100>steps*5*(room//26)
    if cut=="jobs":
        return n+1>steps*5*(room//21)
    return False


if __name__=="__main__":
    seats=load(HERE/"stage-seats-4.csv")
    steady,peak=verify(seats,4)
    require(exclude_next(len(seats),4,"bytes"),"unverified optimum")
    print("D 100, T",len(seats)-100,"steady",steady,"peak extra",peak,
          "remaining",12750-steady-peak,"KiB/s")
