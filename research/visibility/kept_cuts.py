"""Short, independently checkable coverage cuts for two nested permission classes."""
from collections import Counter,defaultdict,deque
from pathlib import Path
from typing import NamedTuple
import csv
import sys

K,T,B,FEE = 1250,9000,13888,596
NS = B*9
HEADER = "gate mask target witnesses capacity groups".split()
HERE = Path(__file__).resolve().parent


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


class Item(NamedTuple):
    group: int
    even: bool
    restricted: bool
    first: bool
    valid: bool


def read(root,gate):
    def binary(name):
        return (root/(name+".bin")).read_bytes()
    phase,count,raw,lag = (binary(n) for n in
                            ("phases","slots",gate+"-rotated",gate+"-rotated-bounds"))
    carry = list(map(int,(root/"carry.txt").read_text().split()))
    check(len(phase)==K and max(phase)<100 and len(carry)==len(count)==T and
          sum(count)==len(lag)==K*90 and len(raw)==154688 and raw[-1]<16,"input")
    entries = []
    seen = set()
    index = 0
    for t,n in enumerate(count):
        check(n<=22 and 0<=carry[t]<320,"clock")
        for j in range(n):
            i,shift = divmod(11*index,8)
            index += 1
            g = int.from_bytes(raw[i:i+3],"little")>>shift & 2047
            if g==2047:
                continue
            check(g<K,"group")
            age = (t-phase[g])%100
            c = (t-age)//100%90
            check((g,c) not in seen and lag[c*K+g]<=age<=58,"selection")
            seen.add((g,c))
            start = (100+t)*B+carry[t]+FEE*j
            first = 2*(start%B+FEE)<=B
            check(age<58 or first,"last half-tick")
            entries.append((start,t,g,c,age,first))
    boundary = next(x for x,t,g,c,age,h in entries if age<54)+T*B
    ticks = defaultdict(list)
    required = []
    for x,t,g,c,age,h in reversed(entries):
        if age<54:
            boundary = x
            required.append((x,g,c))
        else:
            earliest = -(-(x+FEE)*1_000_000//NS)
            usable = earliest*NS<=boundary*1_000_000
            ticks[t].append(Item(g,(g+c)%2==0,age==58,h,usable))
    return required,dict(ticks)


def sets(ticks,even,good):
    return {r.group for part in ticks.values() for r in part
            if (r.even or not even) and (r.valid or not good)}


def limits(part):
    good = sum(x.valid for x in part)
    first_good = sum(x.valid and x.first for x in part)
    first_bad = sum(not x.valid and x.first for x in part)
    restricted = sum(x.restricted for x in part)
    return good,good-max(0,restricted-first_bad),first_good


def capacity(ticks,subset,even):
    """Count valid witnesses in a proposed cut. No assignment or solver."""
    result = 0
    for part in ticks.values():
        g,u,v = limits(part)
        counts = Counter(x.restricted for x in part
                         if x.group in subset and (x.group not in even or x.even))
        result += min(g,min(u,counts[False])+min(v,counts[True]))
    return result


def evidence(ticks,full,parity,target,require_even):
    # Keep one existing witness per old covered group except the target.
    # In a residual search the target is the sole missing witness.
    allowed = full|{target}
    even = parity|({target} if require_even else set())
    graph = defaultdict(set)
    used = {target}
    def link(a,b,cap,taken):
        check(0<=taken<=cap,"witness flow")
        if taken<cap:
            graph[a].add(b)
        if taken:
            graph[b].add(a)
    for i,part in ticks.items():
        g,u,v = limits(part)
        flow = [0,0]
        for x in part:
            if x.group not in allowed or (x.group in even and not x.even):
                continue
            taken = x.valid and x.group not in used
            link(x.group,(i,x.restricted),1,int(taken))
            if taken:
                flow[x.restricted] += 1
                used.add(x.group)
        link((i,False),(i,),u,flow[0])
        link((i,True),(i,),v,flow[1])
        link((i,),None,g,sum(flow))
    check(used==allowed,"baseline")
    reached = {target}
    queue = deque(reached)
    while queue:
        for y in graph[queue.popleft()]:
            if y is None:
                return None
            if y not in reached:
                reached.add(y)
                queue.append(y)
    return reached&allowed


def generate(src):
    for gate in ("early","original"):
        _,ticks = read(src,gate)
        full,parity = [sets(ticks,m,True) for m in (False,True)]
        for mode,prior in enumerate((full,parity)):
            for target in sorted(sets(ticks,mode,False)-prior):
                subset = evidence(ticks,full,parity,target,mode)
                if subset is not None:
                    even = parity|({target} if mode else set())
                    cap = capacity(ticks,subset,even)
                    check(cap<len(subset),"cut")
                    yield (gate,("full","parity")[mode],target,len(subset),cap,
                           " ".join(map(str,sorted(subset))))


def verify(src,dst,cert):
    # Read both layouts directly. This path does not use the cut search or
    # any of the cost-flow, matching or table generation code.
    with cert.open(newline="",encoding="ascii") as f:
        reader = csv.DictReader(f)
        check(reader.fieldnames==HEADER,"columns")
        rows = list(reader)
    count = 0
    for gate in ("early","original"):
        for name in ("slots.bin","phases.bin","carry.txt",gate+"-rotated-bounds.bin"):
            check((src/name).read_bytes()==(dst/name).read_bytes(),"changed clock")
        old,ticks = read(src,gate)
        new,after = read(dst,gate)
        check(old==new and ticks.keys()==after.keys(),"mandatory or tick")
        for t,part in ticks.items():
            check(sorted(x.group for x in part)==sorted(x.group for x in after[t]),"moved ID")
            check([(x.first,x.valid) for x in part]==[(x.first,x.valid) for x in after[t]],
                  "changed slots")
        full,parity = [sets(ticks,m,True) for m in (False,True)]
        for mode,prior in enumerate((full,parity)):
            name = ("full","parity")[mode]
            cand = sets(ticks,mode,False)
            final = sets(after,mode,True)
            check(prior<=final<=cand,"lost a beneficiary")
            blocked = set()
            for r in rows:
                if r["gate"]!=gate or r["mask"]!=name:
                    continue
                target = int(r["target"])
                subset = set(map(int,r["groups"].split()))
                check(target in cand-prior and target not in blocked,"invalid target")
                check(target in subset and subset-{target}<=full,"witnesses")
                even = parity|({target} if mode else set())
                bound = capacity(ticks,subset,even)
                check(int(r["capacity"])==bound<len(subset)==int(r["witnesses"]),"bad cut")
                blocked.add(target)
                count += 1
            check(cand-blocked==final,"unexplained group")
            print(gate,name,"candidates",len(cand),"excluded",len(blocked),"achieved",len(final))
    check(count==len(rows),"unexpected row")


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--generate":
        out = csv.writer(sys.stdout,lineterminator="\n")
        out.writerow(HEADER)
        out.writerows(generate(Path(sys.argv[2])))
    elif len(sys.argv)==3:
        verify(Path(sys.argv[1]),Path(sys.argv[2]),HERE/"kept-cuts.csv")
    else:
        raise SystemExit("kept_cuts.py REPAIRED KEPT | --generate REPAIRED")
