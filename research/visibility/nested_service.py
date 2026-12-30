"""Two service classes without independent port switches. Integer optimality certificates."""
from collections import defaultdict
from heapq import heappop,heappush
from itertools import accumulate
from pathlib import Path
from runpy import run_path
from shutil import copyfile
import csv
import sys

HERE = Path(__file__).resolve().parent
m = run_path(str(HERE/"tail_check.py"))
K,N,T,B,FEE,PHASE,check,s,win = (m[k] for k in ("K","N","T","B","FEE","PHASE","check","s","win"))
IDLE = s["EMPTY"]
FIELDS = ("gate conflicts base frozen_extra flexible_extra full mandatory_min full_min "
          "mandatory_run full_run moved changed dual forced capacity omit_price saturated impossible pinned_floor_groups").split()


def ids(raw,starts,counts,lag):
    s["verify"](raw,PHASE,counts,lag)
    plan = []
    for h,x in enumerate(starts[:N]):
        g = s["at"](raw,h)
        plan.append(-1 if g==IDLE else ((x//B-PHASE[g])//100%90)*K+g)
    return plan


def frozen(plan,soft):
    # Delete occupied positions and jobs before optimizing the residual.
    index = list(accumulate([int(i==-1) for i in plan]*2,initial=0))
    used = set(plan)
    options = [(index[a],index[b]) for i,(a,b) in enumerate(soft) if i not in used]
    check(len(options)==index[N],"residual size")
    if not options:
        return 0
    return win["certify"](options,win["assign"](options,index[N]))[0]


def compress(windows,plan):
    n = len(plan)
    cuts = sorted({x%n for ab in windows for x in ab}|{0,n})
    reverse = {v:t for t,v in enumerate(cuts)}
    def locate(x):
        return x//n*(len(cuts)-1)+reverse[x%n]
    sizes = [b-a for a,b in zip(cuts,cuts[1:])]
    old = {i:t for t,(a,b) in enumerate(zip(cuts,cuts[1:])) for i in plan[a:b] if i!=-1}
    return cuts,sizes,old,[(locate(a),locate(b)) for a,b in windows]


def optimize(windows,old,sizes,omit):
    """Successive minimum-cost augmentations. Omission is a capacitated final bucket."""
    period = len(sizes)
    caps = sizes+[omit]
    pos = dict(old)
    price = [0]*len(caps)
    # Equal cost, same window and same origin: only one representative per
    # occupied bucket is needed for a single alternating path.
    members = [defaultdict(dict) for _ in caps]
    load = [0]*len(caps)
    keys = [(a,b,old.get(i,-1)) for i,(a,b) in enumerate(windows)]
    def attach(i,t):
        members[t][keys[i]][i] = None
        load[t] += 1
    for i,t in old.items():
        attach(i,t)
    todo = sorted((i for i in range(len(windows)) if i not in old),
                  key=lambda i:(windows[i][1]-windows[i][0],i))
    check(0<=omit<=len(todo),"omission capacity")
    for i in todo[:omit]:
        pos[i] = period
        attach(i,period)
    for root in todo[omit:]:
        prev,queue = {},[]
        def edge(t,d,i):
            if caps[t] and (t not in prev or d<prev[t][0]):
                prev[t] = d,i
                heappush(queue,(d,load[t]==caps[t],t))
        def relax(i,base):
            a,b,k = keys[i]
            if k<0:
                edge(period,base+price[period],i)
            for v in range(a,b):
                t = v%period
                edge(t,base+price[t]+int(k>=0 and t!=k),i)
        relax(root,0)
        while queue:
            d,full,t = heappop(queue)
            if prev[t][0]!=d:
                continue
            if not full:
                break
            for (_,_,k),group in members[t].items():
                relax(next(iter(group)),d-price[t]-int(k>=0 and k!=t))
        else:
            raise ValueError("mandatory assignments infeasible")
        for u,(distance,_) in prev.items():
            price[u] += max(0,d-distance)
        while True:
            i = prev[t][1]
            attach(i,t)
            if i==root:
                pos[i] = t
                break
            t,pos[i] = pos[i],t
            group = members[t][keys[i]]
            del group[i]
            load[t] -= 1
            if not group:
                del members[t][keys[i]]
    return pos,price


def expand(plan,cuts,old,pos,price):
    # Within each equivalent bucket, keep every old physical position possible.
    period = len(cuts)-1
    pending = [[] for _ in range(period)]
    for i,t in pos.items():
        if t!=period and t!=old.get(i):
            pending[t].append(i)
    result = list(plan)
    for t,(a,b) in enumerate(zip(cuts,cuts[1:])):
        free = [h for h in range(a,b) if plan[h]==-1 or pos[plan[h]]!=t]
        check(len(pending[t])<=len(free),"bucket overflow")
        for h in free:
            result[h] = -1
        for h,i in zip(free,sorted(pending[t])):
            result[h] = i
    prices = [price[t] for t,(a,b) in enumerate(zip(cuts,cuts[1:])) for _ in range(b-a)]
    return result,prices+[price[-1]]


def dual(windows,base,plan,prices):
    """Check without optimizing. Prices are per original physical position plus omission."""
    n = len(base)
    check(len(prices)==n+1 and min(prices)>=0,"prices")
    check(len(plan)==len(windows)==n,"shape")
    old = {i:h for h,i in enumerate(base) if i!=-1}
    now = {i:h for h,i in enumerate(plan) if i!=-1}
    check(len(now)==n-plan.count(-1) and old.keys()<=now.keys(),"missing mandatory job")
    check(all(0<=i<n for i in now),"job number")
    for i,h in now.items():
        a,b = windows[i]
        check((h-a)%n<b-a,"eligibility")
    # In the relaxed minimum, an original job either stays for its price,
    # or pays one plus the price of an eligible position. Optional jobs
    # may instead pay the price of the omission bucket.
    value = -sum(prices[:n])-prices[-1]*(n-len(now))
    doubled = prices[:n]*2
    best = {}
    for i,(a,b) in enumerate(windows):
        if (a,b) not in best:
            best[a,b] = min(doubled[a:b],default=prices[-1]+1)
        if i in old:
            check((old[i]-a)%n<b-a,"invalid original position")
            value += min(prices[old[i]],1+best[a,b])
        else:
            value += min(prices[-1],best[a,b])
    moved = sum(now[i]!=h for i,h in old.items())
    check(value==moved,"unclosed price bound")
    return value


def inputs(root,gate):
    one,half = root/"spread-1000",root/"spread-500"
    prefix = gate+"-rotated"
    for name in ("slots.bin","phases.bin","carry.txt",prefix+"-bounds.bin"):
        check((one/name).read_bytes()==(half/name).read_bytes(),"different contexts")
    counts = (one/"slots.bin").read_bytes()
    carry = list(map(int,(one/"carry.txt").read_text(encoding="ascii").split()))
    check((one/"phases.bin").read_bytes()==PHASE,"phase")
    check(m["slots"]["validate"](-351,list(counts))==carry,"public calendar")
    starts = m["clock"](counts,carry)
    lag = (one/(prefix+"-bounds.bin")).read_bytes()
    hard,soft = [m["intervals"](starts,lag,t) for t in (124992,62496)]
    old,new = [ids((folder/(prefix+".bin")).read_bytes(),starts,counts,lag)
               for folder in (one,half)]
    win["certify"](hard,old)
    win["certify"](soft,new)
    conflicts = sum(i>=0 and j>=0 and i%K!=j%K for i,j in zip(old,new))
    keep = set(old)-{-1}
    hybrid = [ab if i in keep else soft[i] for i,ab in enumerate(hard)]
    return old,hard,soft,hybrid,counts,lag,starts,conflicts


def encode(plan):
    return s["pack"]([IDLE if i==-1 else i%K for i in plan])


def required(plan,starts):
    # No extra marker: each unselected job has to use a later tick, since
    # the original selected set already has maximum cardinality at 1 ms.
    return [i if i>=0 and (x//B-PHASE[i%K])%100<54 else -1
            for i,x in zip(plan,starts)]


def audit(data,raw,prices):
    old,hard,soft,hybrid,counts,lag,starts,conflicts = data
    full = ids(raw,starts,counts,lag)
    base = required(full,starts)
    check(set(base)==set(old),"changed mandatory IDs")
    strict,_,_ = win["certify"](hard,base)
    total,forced,capacity = win["certify"](hybrid,full)
    moved = dual(hybrid,old,full,prices)
    changed = sum(i!=j for i,j in zip(old,full))
    check(changed==moved+total-strict,"physical changes")
    scores = [s["audit"](s["verify"](encode(p),PHASE,counts,lag)) for p in (base,full)]
    free,pinned,_ = closure(old,hybrid)
    kept = set(old)
    possible = bytearray(not flag or i in kept for i,flag in enumerate(pinned))
    bound = s["audit"](possible)
    check(bound[2:4]==scores[1][2:4],"unclosed group or streak bound")
    count = sum(sum(possible[g::K])==bound[2] for g in range(K))
    return [conflicts,strict,frozen(old,soft),total-strict,total,
            scores[0][2],scores[1][2],scores[0][3],scores[1][3],
            moved,changed,moved,forced,capacity,prices[-1],free.count(0),possible.count(0),count]


def closure(base,windows):
    # Start at old idle positions. A mandatory job with a reachable alternative
    # can vacate its own position. The complement is saturated by mandatory jobs.
    n = len(base)
    free = bytearray(i==-1 for i in base)
    while True:
        old_count = sum(free)
        prefix = list(accumulate(free*2,initial=0))
        for h,i in enumerate(base):
            if not free[h]:
                a,b = windows[i]
                if prefix[a]!=prefix[b]:
                    free[h] = 1
        if old_count==sum(free):
            break
    pinned = bytearray(prefix[a]==prefix[b] for a,b in windows)
    check(sum(pinned[i] for i in base if i!=-1)==n-sum(free),"mandatory cut")
    return free,pinned,prefix


def fast_solve(plan,windows,total):
    # Removing a saturated cut is optional. A uniform high price on its
    # positions lifts the reduced price certificate back to the full problem.
    free,pinned,prefix = closure(plan,windows)
    opened = [h for h,v in enumerate(free) if v]
    allowed = [i for i,v in enumerate(pinned) if not v]
    index = {i:j for j,i in enumerate(allowed)}
    partial = [index[plan[h]] if plan[h]!=-1 else -1 for h in opened]
    small = [(prefix[windows[i][0]],prefix[windows[i][1]]) for i in allowed]
    quota = total-(len(plan)-len(opened))
    if not opened:
        check(quota==0,"no space")
        return list(plan),[0]*(len(plan)+1)
    cuts,sizes,old,spans = compress(small,partial)
    pos,price = optimize(spans,old,sizes,len(allowed)-quota)
    reduced,pay = expand(partial,cuts,old,pos,price)
    if len(allowed)==quota:
        # The empty omission bucket has no edge in the reduced problem. Give it
        # a price at least as high as every optional job actually paid.
        pay[-1] = max(pay)
    full = list(plan)
    prices = [max(pay)+1]*len(plan)+[pay[-1]]
    for j,h in enumerate(opened):
        full[h] = allowed[reduced[j]] if reduced[j]!=-1 else -1
        prices[h] = pay[j]
    return full,prices


def solve(data):
    plan,_,_,windows = data[:4]
    total = win["certify"](windows,win["assign"](windows,N))[0]
    full,prices = fast_solve(plan,windows,total)
    return encode(full),bytes(prices)


def build(root,out):
    out.mkdir()
    for name in ("phases.bin","slots.bin","carry.txt"):
        copyfile(root/"spread-1000"/name,out/name)
    with (out/"nested-service.csv").open("x",encoding="ascii",newline="") as f:
        w = csv.writer(f,lineterminator="\n")
        w.writerow(FIELDS)
        for gate in ("early","original"):
            data = inputs(root,gate)
            raw,prices = solve(data)
            name = gate+"-rotated"
            copyfile(root/"spread-1000"/(name+"-bounds.bin"),out/(name+"-bounds.bin"))
            (out/(name+".bin")).write_bytes(raw)
            (out/(name+"-prices.bin")).write_bytes(prices)
            details = audit(data,raw,prices)
            print(gate,*details)
            w.writerow([gate,*details])


if __name__=="__main__":
    if len(sys.argv)!=3:
        raise SystemExit("nested_service.py RESULT NEW_DIRECTORY")
    build(*map(Path,sys.argv[1:]))
