"""Verify the worst-group upper bound and search for shorter outages at the same total."""
from pathlib import Path
from runpy import run_path
from itertools import accumulate
from collections import deque
from struct import unpack
import sys
import csv

core=run_path(str(Path(__file__).with_name("shared_schedule.py")))
check,pack,verify,audit=(core[k] for k in ("check","pack","verify","audit"))
K,T,N=1250,9000,112500
IDLE=2047


def improve(plan,phase,slots,lag,floor,limit,windows=None):
    # A local exchange is only a candidate generator. The final plan is
    # checked independently, including the circular boundary.
    result=list(plan)
    prefix=list(accumulate(slots,initial=0))
    ticks=[t for t,n in enumerate(slots) for _ in range(n)]
    def positions(i,r):
        if windows is None:
            a=prefix[(r+lag[i])%T]+(r+lag[i])//T*N
            b=prefix[(r+63)%T]+(r+63)//T*N
        else:
            a,b=windows[i]
        for h in range(a,b):
            yield h%N,ticks[h%N]+h//N*T
    scheduled=bytearray(1 if a else 0 for a in verify(pack(plan),phase,slots,lag))
    counts=[sum(scheduled[g::K]) for g in range(K)]
    changed=0
    for _ in range(6):
        before=changed
        for start in range(N):
            if scheduled[start]:
                continue
            # Does this cyclic window miss every update?
            candidates=[(start+j*K)%N for j in range(limit+1)]
            if any(scheduled[i] for i in candidates):
                continue
            prev={i:None for i in candidates}
            q=deque(candidates)
            best=None
            while q and best is None:
                width=len(q)
                for _ in range(width):
                    i=q.popleft()
                    r=i//K*100+phase[i%K]
                    for h,t in positions(i,r):
                        tick=t%T
                        v=result[h]
                        if v==IDLE:
                            raise ValueError("augmenting path despite maximum total")
                        old=((tick-phase[v])//100%90)*K+v
                        if old in prev:
                            continue
                        prev[old]=(i,h)
                        q.append(old)
                        if v==start%K or counts[v]<=floor:
                            continue
                        left=right=1
                        while left<=limit and not scheduled[(old-left*K)%N]:
                            left+=1
                        while right<=limit and not scheduled[(old+right*K)%N]:
                            right+=1
                        if left+right-1>limit:
                            continue
                        key=(left+right,-counts[v],t-r,old)
                        if best is None or key<best:
                            best=key
            if best:
                old=best[-1]
                scheduled[old]=0
                counts[old%K]-=1
                while prev[old] is not None:
                    old,h=prev[old]
                    result[h]=old%K
                scheduled[old]=1
                counts[old%K]+=1
                changed+=1
        if before==changed:
            break
    return result,changed


def proof(phase,slots,lag,mask):
    check(len(mask)==K+T and max(mask)==1 and sum(mask[:K])>0,"cut bitmap")
    groups,times=mask[:K],mask[K:]
    prefix=list(accumulate(times+times,initial=0))
    capacity=sum(on*n for on,n in zip(times,slots))
    forced=0
    for i,delay in enumerate(lag):
        g=i%K
        if groups[g]:
            t=i//K*100+phase[g]
            forced+=prefix[t+63]-prefix[t+delay]==63-delay
    size=sum(groups)
    return [size,sum(times),forced,capacity,90+(capacity-forced)//size]


def run_bound(name,phase,slots,lag,maximum):
    if name.endswith("-aligned"):
        check(maximum<N,"some omission necessary")
        return 1
    if name=="original-rotated":
        selected=list(range(448,468,2))
        first=10
    else:
        g,first={"original-uniform":(408,10),"early-uniform":(60,3),
                 "early-rotated":(448,10)}[name]
        selected=[g]
    possible=set()
    for g in selected:
        for j in (first,first+1):
            t=j*100+phase[g]
            possible.update(k%T for k in range(t+lag[j*K+g],t+63) if slots[k%T])
    check(sum(slots[k] for k in possible)<len(selected),"consecutive miss certificate")
    return 2


def reorder(ages,phase,slots,lag,peak,witness=None):
    # Keep the delivered IDs, shorten individual deadlines using the distances
    # between successive admitted generations, then test the resulting schedule.
    from heapq import heapify,heappush,heappop
    ready=[[] for _ in range(T)]
    for g in range(K):
        active=[i for i,x in enumerate(ages[g::K]) if x]
        prev=active[-1]-90
        for j in active:
            delta=lag[j*K+g]
            wait=min(62,peak-10-100*(j-prev))
            if delta>wait:
                if witness is not None:
                    witness.extend(["job",g,j,delta,wait])
                return None
            ready[(100*j+phase[g]+delta)%T].append((wait-delta,g))
            prev=j
    heap=[]
    for turn in range(4):
        old=sorted(heap)
        plan=[]
        for t,n in enumerate(slots):
            for tail,g in ready[t]:
                heappush(heap,(t+tail,g))
            if heap and heap[0][0]<t:
                if witness is not None:
                    end=turn*T+t
                    jobs=capacity=0
                    for x in range(end-1,-1,-1):
                        jobs+=sum(x+tail<end for tail,_ in ready[x%T])
                        capacity+=slots[x%T]
                        if jobs>capacity:
                            witness.extend(["interval",x%T,end-x,jobs,capacity])
                            break
                    check(witness,"no interval witness")
                return None
            for _ in range(n):
                plan.append(heappop(heap)[1] if heap else IDLE)
        heap=[(d-T,g) for d,g in heap]
        heapify(heap)
        if turn and old==sorted(heap):
            age=verify(pack(plan),phase,slots,lag)
            check(all(bool(x)==bool(y) for x,y in zip(age,ages)),"admitted set changed")
            check(audit(age)[6]<=peak,"peak")
            return plan
    raise ValueError("unknown periodic closure")


def ranges(bits):
    from itertools import groupby
    i=0
    result=[]
    for bit,items in groupby(bits):
        end=i+sum(1 for _ in items)
        if bit:
            result.append(f"{i}-{end}")
        i=end
    return " ".join(result)


def decode(text,size):
    result=bytearray(size)
    for item in text.split():
        a,b=map(int,item.split("-"))
        check(0<=a<b<=size and not any(result[a:b]),"cut range")
        result[a:b]=bytes([1])*(b-a)
    return bytes(result)


def make(root,raw,out):
    from shutil import copyfile
    out.mkdir()
    for f in ("phases.bin","slots.bin"):
        copyfile(root/f,out/f)
    phase=(root/"phases.bin").read_bytes()
    slots=(root/"slots.bin").read_bytes()
    with (root/"shared-schedule.csv").open(encoding="ascii",newline="") as f:
        source=list(csv.DictReader(f))
    details=[]
    with (out/"shared-schedule.csv").open("x",encoding="ascii",newline="") as f, \
         (out/"floor-cuts.csv").open("x",encoding="ascii",newline="") as z:
        w=csv.writer(f,lineterminator="\n")
        cuts=csv.writer(z,lineterminator="\n")
        w.writerow("input bound max_lag jobs assigned miss worst run empty stale peak gap width exchanges".split())
        cuts.writerow("name groups ticks forced capacity ceiling group_ranges tick_ranges".split())
        for record in source:
            name=record["input"]+"-"+record["bound"]
            bounds=name+"-bounds.bin"
            copyfile(root/bounds,out/bounds)
            lag=(root/bounds).read_bytes()
            total=int(record["assigned"])
            mask=(raw/f"{name}-cut.bin").read_bytes()
            cert=proof(phase,slots,lag,mask)
            floor=cert[-1]
            cuts.writerow([name,*cert,ranges(mask[:K]),ranges(mask[K:])])
            limit=run_bound(name,phase,slots,lag,total)
            width=2 if limit==1 else 3
            plan=unpack("<112500H",(raw/f"{name}-{width}.u16").read_bytes())
            selected=verify(pack(plan),phase,slots,lag)
            for g in range(K):
                for j in range(0,90,width):
                    check(any(selected[j*K+g:(j+width)*K:K]),"required block")
            plan,changed=improve(plan,phase,slots,lag,floor,limit)
            age=verify(pack(plan),phase,slots,lag)
            best=audit(age)
            low=(limit+1)*100+9
            while low+1<best[6]:
                middle=(best[6]+low)//2
                trial=reorder(age,phase,slots,lag,middle)
                if trial is None:
                    low=middle
                else:
                    plan=trial
                    best=audit(verify(pack(plan),phase,slots,lag))
            witness=[]
            check(reorder(age,phase,slots,lag,best[6]-1,witness) is None and witness,"peak")
            details.append([name,best[6]-1,*witness])
            path=out/(name+".bin")
            path.write_bytes(pack(plan))
            metrics=audit(verify(path.read_bytes(),phase,slots,lag))
            check(metrics==best,"summary")
            check((metrics[0],metrics[2],metrics[3])==(total,floor,limit),"bound not attained")
            w.writerow([record["input"],record["bound"],max(lag),N,*metrics,width,changed])


    with (out/"floor-age.csv").open("x",encoding="ascii",newline="") as f:
        csv.writer(f,lineterminator="\n").writerows([
            ["name","rejected_peak","kind","start_or_group","length_or_cycle","forced_or_lag","slots_or_limit"],
            *details])


if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("floor_check.py PLANS FLOW_OUTPUT NEW_DIRECTORY")
    make(*map(Path,sys.argv[1:]))
