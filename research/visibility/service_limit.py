"""Layout-independent cuts, then exact spacing costs in fixed per-tick blocks."""
import csv
from itertools import accumulate
from pathlib import Path
from runpy import run_path
import sys

HERE = Path(__file__).resolve().parent
m = run_path(str(HERE/"tail_check.py"))
K,T,N,B,FEE,PHASE,check = (m[k] for k in ("K","T","N","B","FEE","PHASE","check"))
slots,win,s = m["slots"],m["win"],m["s"]
INTERVALS = [(4338,4869),(8658,9549)]
GAPS = [0,1,8,16,32,64,125,250,375,457]


def cuts(lag):
    # Give the scheduler every byte except public jobs forced into each span.
    high,tails,_ = slots["a"]["m"]["streams"](90)
    check(len(lag)==N and max(lag)<=50,"release")
    used = set()
    seen = set()
    for left,right in INTERVALS:
        ticks = {t%T for t in range(left,right)}
        check(len(ticks)==right-left and ticks.isdisjoint(used),"common capacity")
        used.update(ticks)
        public = sum(high[t] for t in ticks)
        public += sum(320*n for t,d,n in tails[0] if (t-left)%T+d<=right-left)
        forced = set()
        for i,d in enumerate(lag):
            r = i//K*100+PHASE[i%K]
            opening = left+(r+d-left)%T
            if opening+54-d<=right:
                forced.add(i)
        check(forced.isdisjoint(seen),"common jobs")
        seen.update(forced)
        available = (right-left)*B-public
        yield left,right,public,len(forced),available//FEE,available%FEE


def conflicts(raw,counts):
    offset = adjacent = best = forced = full = peak = 0
    for n in counts:
        active = [s["at"](raw,h)!=s["EMPTY"] for h in range(offset,offset+n)]
        offset += n
        j = sum(active)
        adjacent += sum(a and b for a,b in zip(active,active[1:]))
        best += max(0,2*j-n-1)
        peak = max(peak,n//(n-j+1))
        if n==j and n>=2:
            full += 1
            forced += j-1
    check(offset==N and forced<=best<=adjacent,"adjacent pairs")
    return adjacent,best,full,forced,peak


def fit(n,gap):
    # Earliest placement within an unchanged block of length n*596.
    return (FEE*n+gap)//(FEE+gap)


def price(counts,carry,lag,gap):
    check(0<=gap<=457 and len(counts)==len(carry)==T,"shape")
    quota = [fit(n,gap) for n in counts]
    check(all(c+n*FEE+gap<=B for c,n in zip(carry,counts)),"inter-tick separation")
    for n,j in zip(counts,quota):
        check(j*(FEE+gap)-gap<=n*FEE<(j+1)*(FEE+gap)-gap,"block optimum")
    # With an exact 1 ms tail the latest end is a tick boundary. Moving
    # within a block changes neither the release nor the deadline test.
    prefix = list(accumulate(quota*2,initial=0))
    windows = []
    for i,d in enumerate(lag):
        r = i//K*100+PHASE[i%K]
        windows.append((prefix[r+d],prefix[r+54]))
    period = sum(quota)
    plan = win["assign"](windows,period)
    total,forced,capacity = win["certify"](windows,plan)
    check(total==N-forced+capacity,"open optimum")
    return period,total,forced,capacity


def main(path,out):
    counts = list((path/"slots.bin").read_bytes())
    carry = list(map(int,(path/"carry.txt").read_text(encoding="ascii").split()))
    check((path/"phases.bin").read_bytes()==PHASE,"phase")
    check(slots["validate"](-351,counts)==carry,"public carry")
    out.mkdir()
    with (out/"service-limit.csv").open("x",encoding="ascii",newline="") as f, \
         (out/"service-gap.csv").open("x",encoding="ascii",newline="") as z:
        w = csv.writer(f,lineterminator="\n")
        v = csv.writer(z,lineterminator="\n")
        w.writerow("gate left right public forced capacity spare loss upper achieved".split())
        v.writerow("gate gap positions optimal forced capacity".split())
        for gate in ("early","original"):
            lag = (path/(gate+"-rotated-bounds.bin")).read_bytes()
            raw = (path/(gate+"-rotated.bin")).read_bytes()
            check(lag==lag[:K]*90,"rotation")
            seen = s["verify"](raw,PHASE,counts,lag)
            check(max(seen)<=63,"one ms")
            got = N-seen.count(0)
            parts = list(cuts(lag))
            upper = N-sum(max(0,d-c) for _,_,_,d,c,_ in parts)
            check(got<=upper,"layout ceiling")
            for row in parts:
                w.writerow([gate,*row,max(0,row[3]-row[4]),upper,got])
            print(gate,got,upper,*conflicts(raw,counts))
            for gap in GAPS:
                result = price(counts,carry,lag,gap)
                if not gap:
                    check(result[1]==got,"zero-gap optimum")
                v.writerow([gate,gap,*result])


if __name__=="__main__":
    if len(sys.argv)!=3:
        raise SystemExit("service_limit.py SPREAD_1000 NEW_DIRECTORY")
    main(*map(Path,sys.argv[1:]))
