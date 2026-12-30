"""Re-time service only. Keep the 90 Hz samples, both public traces and 645 floor."""
from bisect import bisect_left
from collections import deque
from itertools import accumulate
from pathlib import Path
from runpy import run_path
import sys

HERE = Path(__file__).resolve().parent
w = run_path(str(HERE/"window_floor.py"))
a,check = w["a"],w["check"]
P,B,FEE,K,HZ,W = (w[k] for k in ("P","B","SIZE","K","HZ","W"))
N = K*HZ
OLD = w["stored"]()
ARRIVAL = OLD[4]
PHASE = bytes(t for t,n in enumerate(ARRIVAL) for _ in range(n))


def close(graph, x, lower):
    """Propagate x[j] <= x[i]+c to a fixed point, without crossing lower."""
    queue = deque(range(P))
    pending = [True]*P
    while queue:
        i = queue.popleft()
        pending[i] = False
        for j,c in graph[i]:
            if x[j]>x[i]+c:
                x[j] = x[i]+c
                check(x[j]>=lower[j],"infeasible calendar")
                if not pending[j]:
                    pending[j] = True
                    queue.append(j)
    return x


def steps(x):
    return [v-u for u,v in zip(x,x[1:]+[x[0]+N])]


def synthesize(lag):
    check(len(lag)==N and lag==lag[:K]*HZ and max(lag)<=50,"early rotated input")
    prefix = list(accumulate(ARRIVAL,initial=0))
    def y(t):
        return K*(t//100)+prefix[t%100]

    high,tails,_ = a["m"]["streams"](HZ)
    graph = [[] for _ in range(P)]
    reverse = [[] for _ in range(P)]
    def edge(i,j,c):
        cost = c-j//P*N
        graph[i].append((j%P,cost))
        reverse[j%P].append((i,cost))

    for i,h in enumerate(high):
        edge(i,i-1,0)
        edge(i,i-W,-645)
        edge(i,i+1,(B-h-319)//FEE)
    intervals = list(a["elastic"]["pressure"]((high,tails)))
    for _,i,n,need in intervals:
        cap = (n*B-need-320)//FEE
        if cap<y(i+n)-y(i-W+1):
            edge(i,i+n,cap)

    # Target the number of released jobs strictly before t, including any
    # still pending from the previous generation. No change to sample time.
    releases = sorted(p+d for p,d in zip(PHASE,lag))
    def target(t):
        j,s = divmod(t,100)
        return (j-1)*K+bisect_left(releases,s)+bisect_left(releases,s+100)
    lower = [y(i-W+1) for i in range(P)]
    for _ in range(3):
        top = close(graph,[y(i) for i in range(P)],lower)
        low = [-v for v in close(reverse,[-u for u in lower],[-u for u in top])]
        aim = [min(hi,max(lo,target(t))) for t,(lo,hi) in enumerate(zip(low,top))]
        x = close(graph,aim,low)
        nums = steps(x)
        starts,crosses,_ = a["residual"](high,nums,B,FEE)
        public = list(accumulate(starts*2,initial=0))
        head = list(accumulate(high*2,initial=0))
        used = list(accumulate(nums*2,initial=0))
        again = False
        for _,i,n,need in intervals:
            complete = public[i+n]-public[i]-int(crosses[(i+n-1)%P])
            short = need-(head[i+n]-head[i])-320*complete
            if short>0:
                edge(i,i+n,used[i+n]-used[i]-(short+FEE-1)//FEE)
                again = True
        if not again:
            # Rounding a convex combination down preserves integral differences.
            # This weight was selected by search, not an optimality theorem.
            z = [(3*v+u)//4 for v,u in zip(x,low)]
            return z[0],steps(z)
    raise ValueError("public intervals still short")


def validate(first,slots):
    row = HZ,FEE,K,first,ARRIVAL,slots
    checks = a["verify"](*row)
    check(min(w["windows"](row))==w["upper"]()[-1]==645,"63 ticks")
    high,tails,_ = a["m"]["streams"](HZ)
    _,carry,replay = a["m"]["build"](high,tails,slots,B,FEE)
    check((*replay[0],*replay[1])==checks[3:],"cross-tick accounting")
    check(all(0<=v<320 for v in carry),"spill")
    return carry


def create(plans,out):
    check((plans/"phases.bin").read_bytes()==PHASE,"changed sampling")
    check((plans/"slots.bin").read_bytes()==bytes(OLD[5]),"unknown source")
    early = (plans/"early-rotated-bounds.bin").read_bytes()
    out.mkdir()
    for name,(first,slots) in (("old",(OLD[3],OLD[5])),("spread",synthesize(early))):
        carry = validate(first,slots)
        folder = out/name
        folder.mkdir()
        (folder/"phases.bin").write_bytes(PHASE)
        (folder/"slots.bin").write_bytes(bytes(slots))
        (folder/"carry.txt").write_text(" ".join(map(str,carry)),encoding="ascii")
        for gate in ("early","original"):
            file = gate+"-rotated-bounds.bin"
            (folder/file).write_bytes((plans/file).read_bytes())
        print(name,first,slots.count(0),min(slots),max(slots),sum(slots))


if __name__=="__main__":
    if len(sys.argv)!=3:
        raise SystemExit("tail_slots.py PLANS NEW_DIRECTORY")
    create(*map(Path,sys.argv[1:]))
