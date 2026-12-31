"""One activation between two periodic tables on the same logical service clock."""
from bisect import bisect_left
from itertools import accumulate
import csv
from pathlib import Path
from runpy import run_path
import sys

s = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/shared_schedule.py"))
T,K,check = (s[k] for k in ("T","K","check"))


def seams(old,new,period):
    # Increment (lo,hi] on the circular array of candidate switch gates.
    diff = [[0]*period for _ in range(4)]

    def mark(channel,lo,hi):
        if hi<=lo:
            return
        a,b = (lo+1)%period,(hi+1)%period
        diff[channel][a] += 1
        diff[channel][b] -= 1
        if b<a:
            diff[channel][0] += 1

    for key in old.keys() | new.keys():
        n = key[0]
        a,b = old.get(key),new.get(key)
        if a==b:
            continue
        if a and b:
            mark(0,a[0],b[0])
            mark(1,b[0],a[0])
            mark(2,min(a[0],b[0]),max(a[0],b[0]))
        else:
            mark(2,n,(a or b)[0])
        mark(3,n,max(x[0] for x in (a,b) if x))
    return [list(accumulate(row)) for row in diff]


def radius(changed):
    # Every subslot must be identical in [gate-r,gate+r).
    points = [i for i,x in enumerate(changed) if x]
    check(points,"no change to activate")
    edge = [points[-1]-len(changed),*points,points[0]+len(changed)]
    result = []
    for i in range(len(changed)):
        k = bisect_left(edge,i)
        result.append(min(i-edge[k-1]-1,edge[k]-i))
    return result


def load(folder,name,phase,slots,lag):
    data = (folder/(name+".bin")).read_bytes()
    s["verify"](data,phase,slots,lag)
    table = []
    sent = {}
    pos = 0
    for t,count in enumerate(slots):
        batch = []
        for sub in range(count):
            g = s["at"](data,pos)
            pos += 1
            batch.append(g)
            if g!=s["EMPTY"]:
                wait = (t-phase[g])%100
                nominal = (t-wait)%T
                sent[nominal,g] = (nominal+wait,sub)
        table.append(batch)
    return table,sent


def bridge(old,new,gate):
    # First successful delivery on or after the nominal boundary in each group.
    last,first = [-2*T]*K,[2*T]*K
    for n,g in old:
        last[g] = max(last[g],n-T if n>=gate else n)
    for n,g in new:
        first[g] = min(first[g],n+T if n<gate else n)
    peak = gap = run = 0
    for g,(a,b) in enumerate(zip(last,first)):
        check(-T<=a<gate<=b<2*T,"empty group")
        x = old[a%T,g][0]+a-a%T
        y = new[b%T,g][0]+b-b%T
        check(x<y,"arrival order")
        peak = max(peak,y+10-a)
        gap = max(gap,y-x)
        run = max(run,(b-a)//100-1)
    return peak,gap,run


def read_pair(base,target,name):
    phase,slots,lag = [(base/file).read_bytes() for file in
                       ("phases.bin","slots.bin",name+"-bounds.bin")]
    for file,value in zip(("phases.bin","slots.bin",name+"-bounds.bin"),(phase,slots,lag)):
        check(value==(target/file).read_bytes(),"calendar inputs differ")
    a,x = load(base,name,phase,slots,lag)
    b,y = load(target,name,phase,slots,lag)
    return a,x,b,y


def compare(base,target,name):
    a,x,b,y = read_pair(base,target,name)
    dup,miss,bad,strict = seams(x,y,T)
    r = radius([u!=v for u,v in zip(a,b)])
    gate = max((i for i in range(T) if not strict[i]),key=r.__getitem__)
    h = r[gate]
    check(all(a[i%T]==b[i%T] for i in range(gate-h,gate+h)),"different routes")
    check(all(0<=bad[i]<=strict[i] and 0<=dup[i]+miss[i]<=bad[i] for i in range(T)),"seam")
    return [name,len(x.keys() & y.keys()),max(dup),dup.index(max(dup)),max(miss),miss.index(max(miss)),
            sum(u==v==0 for u,v in zip(dup,miss)),bad.count(0),strict.count(0),bad[0],gate,h,
            *bridge(x,y,gate),*bridge(y,x,gate)]


if __name__=="__main__":
    base,target = map(Path,sys.argv[1:])
    writer = csv.writer(sys.stdout,lineterminator="\n")
    writer.writerow("name common max_dup dup_at max_lost lost_at once exact strict wrong_zero gate radius "
                    "peak gap run reverse_peak reverse_gap reverse_run".split())
    for gate in ("original","early"):
        writer.writerow(compare(base,target,gate+"-rotated"))
