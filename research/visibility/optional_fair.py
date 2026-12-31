"""Choose who retains an extra under an exact next-start guard. Offline only."""
from collections import Counter,defaultdict
from heapq import heappop,heappush
from pathlib import Path
from runpy import run_path
from shutil import copyfile
from typing import NamedTuple
import csv
import sys

HERE = Path(__file__).resolve().parent
q = run_path(str(HERE/"optional_spacing.py"))
m,B,K,S,P,NS,BYTE,check = (q[k] for k in ("m","B","K","SPACING","PERIOD","NS","BYTE","check"))


class Item(NamedTuple):
    slot: int
    group: int
    tight: bool   # lag 58 requires payment within the first half tick
    first: bool   # eligible for any optional job
    blocked: bool


class Flow:
    def __init__(self):
        self.edges = []
        self.adj = defaultdict(list)

    def edge(self,u,v,capacity,cost=0):
        idx = len(self.edges)
        self.adj[u].append(idx)
        self.adj[v].append(idx+1)
        self.edges.extend(([u,v,capacity,cost],[v,u,0,-cost]))
        return idx

    def solve(self,k):
        # Each augmenting path ends in a unit capacity marginal-cost arc.
        potential = [0]*len(self.adj)
        for _ in range(k):
            dist = {0:0}
            prev = {}
            heap = [(0,0)]
            while heap:
                d,u = heappop(heap)
                if d!=dist[u]:
                    continue
                for idx in self.adj[u]:
                    _,v,cap,c = self.edges[idx]
                    if not cap:
                        continue
                    price = c+potential[u]-potential[v]
                    check(price>=0,"negative reduced cost")
                    new = d+price
                    if v not in dist or new<dist[v]:
                        dist[v],prev[v] = new,idx
                        heappush(heap,(new,v))
            check(1 in dist,"missing assignment")
            for u,d in dist.items():
                potential[u] += d
            v = 1
            while v:
                j = prev[v]
                self.edges[j][2] -= 1
                self.edges[j^1][2] += 1
                v = self.edges[j][0]
        self.verify(k)

    def verify(self,k):
        # Recompute prices from scratch on every residual arc, including
        # vertices that the last shortest path could no longer reach.
        balance = Counter()
        for j in range(0,len(self.edges),2):
            u,v,cap,_ = self.edges[j]
            amount = self.edges[j+1][2]
            check(min(cap,amount)>=0,"capacity")
            balance[u] -= amount
            balance[v] += amount
        check({x:v for x,v in balance.items() if v}==({0:-k,1:k} if k else {}),"conservation")
        prices = defaultdict(int)
        for _ in range(len(self.adj)+1):
            for u,v,cap,c in self.edges:
                if cap and prices[u]+c<prices[v]:
                    prices[v] = prices[u]+c
            if all(not cap or c+prices[u]>=prices[v] for u,v,cap,c in self.edges):
                return
        raise ValueError("negative residual cycle")


def choose(ticks,base):
    flow = Flow()
    count = Counter(r.group for tick in ticks for r in tick)
    radix = sum(count.values())+1
    key = {g:i for i,g in enumerate(sorted(count),2)}
    for g,n in count.items():
        for loss in range(1,n+1):
            remaining = base[g]+n-loss
            check(0<=remaining<90,"per-group load")
            price = radix**(90-remaining)
            if loss==n:
                price += radix**91
            flow.edge(key[g],1,1,price)
    targets = {x.slot:key[x.group] for tick in ticks for x in tick}
    return route(flow,ticks,targets,2+len(count))


def route(flow,ticks,targets,offset):
    need = 0
    arc = {}
    for j,tick in enumerate(ticks):
        t = offset+3*j
        b = sum(x.blocked for x in tick)
        need += b
        tight = sum(x.tight for x in tick)
        first_bad = sum(x.first and x.blocked for x in tick)
        first_ok = sum(x.first and not x.blocked for x in tick)
        flow.edge(0,t,b)
        flow.edge(t,t+1,b-max(0,tight-first_ok))
        flow.edge(t,t+2,first_bad)
        for x in tick:
            arc[x.slot] = flow.edge(t+1+x.tight,targets[x.slot],1,int(not x.blocked))
    flow.solve(need)
    return {h for h,i in arc.items() if flow.edges[i^1][2]}


def order(ticks,losses):
    # Destination position -> source position. Reserve early places for tight
    # jobs, keeping old positions whenever possible within the same class.
    sources = {}
    for tick in ticks:
        for blocked in (False,True):
            jobs = [r for r in tick if (r.slot in losses)==blocked]
            free = [r for r in tick if r.blocked==blocked]
            check(len(jobs)==len(free),"class sizes")
            for tight in (True,False):
                pending = [x for x in jobs if x.tight==tight]
                for x in pending:
                    if x in free:
                        sources[x.slot] = x.slot
                        free.remove(x)
                for x in pending:
                    if sources.get(x.slot)==x.slot:
                        continue
                    dest = min((r for r in free if not tight or r.first),
                               key=lambda r:(r.slot in losses)==blocked)
                    sources[dest.slot] = x.slot
                    free.remove(dest)
            check(not free,"tick assignment")
    check(sorted(sources)==sorted(sources.values()),"not a permutation")
    return sources


def coverage_cut(ticks,losses):
    """At most one witness per benefiting group. Extract the tight blocking set."""
    groups = {x.group for tick in ticks for x in tick}
    used = set()
    graph = defaultdict(set)
    def connect(a,b,capacity,flow):
        check(0<=flow<=capacity,"witness capacity")
        if flow<capacity:
            graph[a].add(b)
        if flow:
            graph[b].add(a)
    caps = []
    for i,tick in enumerate(ticks):
        total = sum(not r.blocked for r in tick)
        restricted = sum(r.tight for r in tick)
        early_bad = sum(r.first and r.blocked for r in tick)
        early_good = sum(r.first and not r.blocked for r in tick)
        cap = (total-max(0,restricted-early_bad),early_good)
        caps.append((total,cap))
        chosen = [0,0]
        for r in tick:
            hit = r.slot not in losses and r.group not in used
            connect(r.group,(i,r.tight),1,int(hit))
            if hit:
                chosen[r.tight] += 1
                used.add(r.group)
        for f in (False,True):
            connect((i,f),(i,),cap[f],chosen[f])
        connect((i,),None,total,sum(chosen))
    seen = groups-used
    todo = list(seen)
    while todo:
        for y in graph[todo.pop()]:
            if y not in seen:
                todo.append(y)
                seen.add(y)
    check(None not in seen,"unclosed witness cut")
    subset = groups.intersection(seen)
    room = 0
    for (total,cap),tick in zip(caps,ticks):
        n = Counter(r.tight for r in tick if r.group in subset)
        room += min(total,sum(min(n[f],cap[f]) for f in (False,True)))
    check(len(groups)-len(subset)+room==len(used),"coverage upper bound")
    return sorted(subset),room

def classify(rows,starts,plan):
    times = q["forward"](rows,S,P,192)
    check(times is not None,"192 ns bound")
    # The next mandatory start, even at the one-second wrap.
    first = next(r.position for r in rows if not r.optional)
    boundary = starts[first]+9000*B
    ticks = defaultdict(list)
    margin = P
    for r,t in reversed(list(zip(rows,times))):
        i = r.position
        x = starts[i]
        if not r.optional:
            boundary = x
            continue
        cap = ((100*B+boundary)*BYTE)//NS
        blocked = cap<r.lo
        check(blocked or t<=cap,"timing-sensitive classification")
        if not blocked:
            margin = min(margin,cap-t)
        g = plan[i]%K
        lag = (x//B-m["PHASE"][g])%100
        first_half = 2*(x%B+m["FEE"])<=B
        check(54<=lag<=58 and (lag<58 or first_half),"optional eligibility")
        ticks[x//B].append(Item(i,g,lag==58,first_half,blocked))
    return [list(reversed(ticks[t])) for t in sorted(ticks)],margin


FIELDS = ("gate candidate_groups covered_before covered_after extra_kept changes "
          "switched min_margin_ns before244 before246 after244 after246 cut_capacity cut_groups").split()


def prepare(result,src,dst,gate):
    name = gate+"-rotated"
    data = m["inputs"](result,gate)
    counts,lag,starts = data[4:7]
    for f in ("slots.bin","phases.bin","carry.txt",name+"-bounds.bin"):
        check((src/f).read_bytes()==(result/"spread-1000"/f).read_bytes(),"context")
        if not (dst/f).exists():
            copyfile(src/f,dst/f)
    raw = (src/(name+".bin")).read_bytes()
    plan = m["ids"](raw,starts,counts,lag)
    rows = [r for r,_ in q["load"](src,gate)]
    ticks,margin = classify(rows,starts,plan)
    return data,plan,rows,ticks,margin


def materialize(data,src,dst,gate,plan,rows,ticks,losses):
    name = gate+"-rotated"
    counts,lag,starts = data[4:7]
    raw = (src/(name+".bin")).read_bytes()
    prices = (src/(name+"-prices.bin")).read_bytes()
    perm = order(ticks,losses)
    out = list(plan)
    for dest,source in perm.items():
        out[dest] = plan[source]
    encoded = m["encode"](out)
    check(m["ids"](encoded,starts,counts,lag)==out,"generation")
    cert = m["audit"](data,encoded,prices)
    check(cert==m["audit"](data,raw,prices),"calendar certificate")
    (dst/(name+".bin")).write_bytes(encoded)
    copyfile(src/(name+"-prices.bin"),dst/(name+"-prices.bin"))
    reread = [r for r,_ in q["load"](dst,gate)]
    def effective(seq):
        return [r._replace(due=min(r.due,r.hi)) for r in seq]
    check(effective(rows)==effective(reread),"position, class and effective deadlines")
    caps = q["limits"](reread,S,P,192)
    with (dst/(gate+"-caps.csv")).open("x",newline="",encoding="ascii") as f:
        w = csv.writer(f,lineterminator="\n")
        w.writerow(["position","group","lo_ns","hi_ns","cap_ns"])
        for r in reread:
            if r.optional:
                w.writerow([r.position,out[r.position]%K,r.lo,r.hi,caps[r.position][-1]])
    denied = {r.slot for t in ticks for r in t if r.blocked}
    check({perm[i] for i in denied}==losses,"loss accounting")
    return out,perm,denied,cert


def arrange(result,src,dst,gate):
    data,plan,rows,ticks,margin = prepare(result,src,dst,gate)
    base = Counter(plan[r.position]%K for r in rows if not r.optional)
    losses = choose(ticks,base)
    subset,room = coverage_cut(ticks,losses)
    out,perm,denied,cert = materialize(data,src,dst,gate,plan,rows,ticks,losses)
    candidates = {plan[i]%K for i in perm}
    before,after = [Counter(p[i]%K for i in perm if i not in denied) for p in (plan,out)]
    info = [gate,len(candidates),len(before),len(after),sum(after.values()),
            sum(i!=j for i,j in perm.items()),len(losses-denied),margin,
            before[244],before[246],after[244],after[246],room," ".join(map(str,subset))]
    return info,[gate,*cert]


def build(result,src,dst):
    dst.mkdir()
    with (dst/"nested-service.csv").open("x",newline="",encoding="ascii") as f:
        table = csv.writer(f,lineterminator="\n")
        table.writerow(m["FIELDS"])
        out = csv.writer(sys.stdout,lineterminator="\n")
        out.writerow(FIELDS)
        for gate in ("early","original"):
            info,values = arrange(result,src,dst,gate)
            table.writerow(values)
            out.writerow(info)


if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("optional_fair.py RESULT REPAIRED NEW_DIRECTORY")
    build(*map(Path,sys.argv[1:]))
