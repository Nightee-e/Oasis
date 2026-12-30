"""Read-only verification. No call to the calendar search or a matching solver."""
import csv
from itertools import accumulate
from pathlib import Path
import sys
import unittest

import tail_check as m
from test_floor_check import tables

HERE = Path(__file__).resolve().parent
K,T,N,B,FEE,check = m.K,m.T,m.N,m.B,m.FEE,m.check


def rows(name):
    with (HERE/name).open(encoding="ascii",newline="") as f:
        return list(csv.DictReader(f))


def windows(counts,carry,lag,tail):
    # Count whole service ticks and then just the usable part of the last
    # tick, independently of the binary searches in both implementations.
    pos = list(accumulate(counts*2,initial=0))
    result = []
    for i,d in enumerate(lag):
        r = i//K*100+m.PHASE[i%K]
        start = pos[r+d]
        t,extra = divmod((r+63)*B-tail,B)
        last = min(counts[t%T],max(0,(extra-carry[t%T])//FEE))
        result.append((start,max(start,pos[t]+last)))
    return result


def total_bound(options,occupied):
    # Work backwards from initially unused positions. A movable job frees
    # its own position. At closure, all remaining jobs are confined to the
    # complement, except for those counted once outside it.
    free = bytearray([1])*N
    for h in occupied:
        if h>=0:
            free[h] = 0
    while True:
        before = sum(free)
        prefix = list(accumulate(free*2,initial=0))
        for h,(a,b) in zip(occupied,options):
            if prefix[b]!=prefix[a]:
                check(h>=0,"missed job could augment")
                free[h] = 1
        if sum(free)==before:
            confined = sum(prefix[b]==prefix[a] for a,b in options)
            return N-confined+(N-before)


def verify_file(path,row,cut,lag):
    service,gate = row["service"],row["gate"]
    us = int(row["us"])
    path = path/f"{service}-{us}"
    counts = list((path/"slots.bin").read_bytes())
    carry = list(map(int,(path/"carry.txt").read_text(encoding="ascii").split()))
    check((path/"phases.bin").read_bytes()==m.PHASE,"wrong phases")
    check((path/(gate+"-rotated-bounds.bin")).read_bytes()==lag,"wrong history")
    check(carry==m.slots["validate"](-351 if service=="spread" else 0,counts),"wrong carry")
    if service=="old":
        check(counts==m.slots["OLD"][-1],"old pattern")
    tail = (us*124992+999)//1000
    options = windows(counts,carry,lag,tail)
    raw = (path/(gate+"-rotated.bin")).read_bytes()
    check(len(raw)==154688 and raw[-1]<16,"table shape")
    occupied = [-1]*N
    age = [0]*N
    h = 0
    for t,n in enumerate(counts):
        for k in range(n):
            byte,shift = divmod(11*h,8)
            g = (int.from_bytes(raw[byte:byte+3],"little")>>shift)&2047
            if g!=2047:
                check(g<K,"group code")
                off = (t-m.PHASE[g])%100
                i = ((t-off)//100%90)*K+g
                a,b = options[i]
                check(occupied[i]==-1 and (h-a)%N<b-a,"invalid appointment")
                age[i] = (9+off)*B+carry[t]+(k+1)*FEE
                check(age[i]+tail<=72*B,"overdue")
                occupied[i] = h
            h += 1
    total = N-occupied.count(-1)
    check(total==int(row["total"])==total_bound(options,occupied),"optimal count")
    fields = ["groups","positions"]
    mask = b"".join(m.floor["decode"](cut[key],n) for key,n in zip(fields,(K,N)))
    size,forced,cap,limit = m.bound(options,mask)
    check([size,forced,cap]==[int(row[k]) for k in ("groups","group_forced","group_positions")],"cut")
    peak = gap = run = 0
    worst = 90
    for g in range(K):
        seen = [(j,x) for j,x in enumerate(age[g::K]) if x]
        check(bool(seen),"empty group")
        worst = min(worst,len(seen))
        ends = [j*100*B+x for j,x in seen]
        for (j,_),end,old in zip(seen,ends,ends[-1:]+ends[:-1]):
            elapsed = (end-old)%(T*B) or T*B
            gap = max(gap,elapsed+tail)
            prior = (old//(100*B))%90
            delta = (j-prior)%90 or 90
            peak = max(peak,end-j*100*B+tail+delta*100*B)
            run = max(run,delta-1)
    check(worst==int(row["minimum"])==limit,"minimum")
    check((run,peak,gap)==tuple(int(row[k]) for k in ("run","peak_bytes","gap_bytes")),"age")
    if service=="spread":
        check(run==int(row["lower"])==(2 if us==1000 else 1),"streak")
        if us==1000:
            check(all(a==b for a,b in (options[j*K+1222] for j in (86,87))),"two missing")
    print(service,gate,us,total,worst,run,round(peak/124992,4))


def audit(path):
    limits = dict(tables())
    details,cuts = rows("tail-service.csv"),rows("tail-cuts.csv")
    for name,data in (("tail-service.csv",details),("tail-cuts.csv",cuts)):
        # A Windows checkout may use CRLF for the two reference CSVs.
        check((path/name).read_text(encoding="ascii")==(HERE/name).read_text(encoding="ascii"),"report")
        check(len(data)==16,"cases")
    for row,cut in zip(details,cuts):
        check(all(cut[k]==row[k] for k in ("service","gate","us")),"cut label")
        verify_file(path,row,cut,limits[row["gate"]+"-rotated"])


class TailTests(unittest.TestCase):
    def test_old_total(self):
        original = rows("../../analysis/clock-margin.csv")
        for r in rows("tail-service.csv"):
            if r["service"]=="old":
                tail = (int(r["us"])*124992+999)//1000
                hit, = [x for x in original if x["gate"]==r["gate"] and
                        x["head_bytes"]=="0" and int(x["tail_bytes"])==tail]
                self.assertEqual(r["total"],hit["optimal"])

    def test_boundary(self):
        c = [12,13]*4500
        pos = m.clock(c,[0]*T)
        window = m.win["window"]
        self.assertEqual(window(pos,0,FEE,FEE),(0,1))
        self.assertEqual(window(pos,0,FEE-1,FEE),(0,0))
        self.assertEqual(window(pos,T*B,T*B+FEE,FEE),(N,N+1))
        with self.assertRaisesRegex(ValueError,"charge"):
            m.clock(c,[B]*T)

    def test_spread_consistency(self):
        data = rows("tail-service.csv")
        self.assertEqual(len({(r["service"],r["gate"],r["us"]) for r in data}),16)
        for r in data:
            if r["service"]!="spread":
                continue
            self.assertEqual(r["run"],r["lower"])
            self.assertGreaterEqual(int(r["minimum"]),79)
            self.assertEqual(int(r["total"]),N-int(r["total_forced"])+int(r["total_positions"]))


if __name__=="__main__":
    if len(sys.argv)==2 and Path(sys.argv[1]).is_dir():
        audit(Path(sys.argv[1]))
    else:
        unittest.main()
