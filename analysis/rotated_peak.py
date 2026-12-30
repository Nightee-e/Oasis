"""Joint peak and transfer certificate for the two rotated calendars."""
from pathlib import Path
from runpy import run_path

c = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/floor_check.py"))
K,N,check = c["K"],c["N"],c["check"]


def lower(gate,phase,slots,delay,cuts):
    # At least len(groups)-8 groups miss both generations 10 and 11.
    early = gate=="early"
    groups = range(418 if early else 448,468,2)
    used = set()
    for g in groups:
        for j in (10,11):
            t = 100*j+phase[g]
            used.update(range(t+delay[j*K+g],t+63))
    check(sum(slots[t] for t in used)==8,"two-generation cut")
    if not early:
        check(all(delay[12*K+g]>=46 for g in groups),"release after two misses")
        return 356

    # A peak of 358 forces the next delivery by nominal+48. Those jobs
    # are not included in the count of ordinary windows ending by 1275.
    lo,hi = 1235,1275
    for g in groups:
        t = 1200+phase[g]
        check(lo<=t+delay[12*K+g] and t+48<hi<t+63,"recovery window")
    mandatory = sum(lo<=i//K*100+phase[i%K]+d and i//K*100+phase[i%K]+63<=hi
                    for i,d in enumerate(delay))
    # The caller verified disjoint cuts and saturation. Count all losses
    # in any intersecting cut, even if only part of the cut intersects.
    loss = sum(miss for start,length,_,_,miss in cuts
               if any((t-start)%len(slots)<length for t in range(lo,hi)))
    check((mandatory,loss,sum(slots[lo:hi]))==(198,73,140),"pressure window")
    check(mandatory-loss+len(groups)-8>sum(slots[lo:hi]),"peak contradiction")
    return 359


def select(plan,windows,before,floor):
    # Traverse individual jobs. Only the endpoints change membership.
    ok = bytearray(bool(x) for x in before)
    count = [sum(ok[g::K]) for g in range(K)]

    def add(root):
        previous = {root:None}
        queue = [root]
        for i in queue:
            for pos in windows[i]:
                pos %= N
                j = plan[pos]
                check(j>=0,"reachable idle slot")
                if j in previous:
                    continue
                previous[j] = i,pos
                if count[j%K]>floor and ok[j-K] and ok[(j+K)%N]:
                    count[j%K] -= 1
                    ok[j] = 0
                    while j!=root:
                        j,p = previous[j]
                        plan[p] = j
                    ok[root] = 1
                    count[root%K] += 1
                    return
                queue.append(j)

    for urgent in (True,False):
        todo = [i for i in range(N) if not ok[i] and windows[i] and count[i%K]<floor]
        todo.sort(key=lambda i:(count[i%K],-len(windows[i])))
        for i in todo:
            if count[i%K]<floor and (not urgent or not ok[i-K] or not ok[(i+K)%N]):
                add(i)
    check(min(count)==floor,"unfilled group")
    return ok


def make(gate,phase,slots,delay,cuts,plan,windows,before,floor):
    peak = lower(gate,phase,slots,delay,cuts)
    wanted = select(plan,windows,before,floor)
    ordered = c["reorder"](wanted,phase,slots,delay,peak)
    check(ordered is not None,"cannot attain peak")
    packed = c["pack"](ordered)
    age = c["verify"](packed,phase,slots,delay)
    stats = c["audit"](age)
    check(stats[:4]==[N-before.count(0),before.count(0),floor,2] and stats[6]==peak,
          "joint bounds")
    deficit = sum(max(0,floor-90+before[g::K].count(0)) for g in range(K))
    lost = sum(a!=0 and b==0 for a,b in zip(before,age))
    check(lost==deficit,"transfer lower bound")
    return packed
