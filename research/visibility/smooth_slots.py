"""Fixed 12/13 groups per tick. T64. Reserve one tick per group before its deadline.
One common head and one friend calendar. Tail blocks may finish in the next tick
only if the deadline of that specific block permits it.
"""
from collections import defaultdict
from heapq import heappop, heappush
from itertools import accumulate
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parent
win = run_path(str(ROOT.parent.parent/"analysis"/"paired_slots.py"))
BLOCK = win["BLOCK"]
K = 1250


def check(ok,reason):
    if not ok:
        raise ValueError(reason)


def phase(group):
    return 2*(group//25)+int(group%25>=12)


def shift_for(hz,offset):
    check(hz in (60,90),"Hz")
    maximum = 7*(hz//10)-1
    if offset is None:
        return maximum
    check(type(offset) is int and 0<=offset<=maximum,"offset")
    return offset


def streams(hz,offset=None):
    check(hz in (60,90),"Hz")
    # Tick 0 at +1 ms. A sample ready on tick r becomes due at r+7*scale.
    scale = hz//10
    shift = shift_for(hz,offset)
    k = 100*hz
    hi,tails,_ = win["work"](64,1,hz)
    q = [12+(i-shift)%2 for i in range(k)]
    check(sum(q)==K*hz and len(hi)==k,"fixed shape")
    return hi,tails,q


def cut(hz,offset=None):
    # The 59 ms interval is relative to the latest allowed public release.
    hi,tails,q = streams(hz,offset)
    left,right = 482*(hz//10),541*(hz//10)
    tail = sum(n*BLOCK for t,w,n in tails[0] if left<=t and t+w<=right)
    head = sum(hi[left:right])
    groups = sum(q[left:right])
    tick = 1_250_000//hz
    upper = (tick*(right-left)-tail-head)//groups
    return tail,head,groups,upper


def schedule(hz,size,offset=None):
    high,tails,groups = streams(hz,offset)
    check(type(size) is int and 0<size<=1500,"bytes")
    return build(high,tails,groups,1_250_000//hz,size)


def build(high,tails,groups,tick,size,drain=0):
    check(len(high)==len(groups) and sum(groups)*size>0,"length")
    carry = []
    starts = []
    crosses = []
    owed = 0
    period = len(groups)
    for i,n in enumerate(groups):
        carry.append(owed)
        free = tick-owed-size*n-high[i]
        check(free>=0,"tick pressure")
        full,rem = divmod(free,BLOCK)
        extra = bool(rem and i+1<period and i+1!=drain)
        owed = BLOCK-rem if extra else 0
        starts.append(full+int(extra))
        crosses.append(extra)
        check(carry[-1]+size*n+high[i]+starts[-1]*BLOCK-owed<=tick,"carried capacity")
    check(owed==0,"wrap")
    counts = [replay(starts,crosses,jobs) for jobs in tails]
    return groups,carry,counts


def replay(starts,crosses,jobs):
    incoming = defaultdict(list)
    net = [-x for x in starts]
    for key,(t,w,n) in enumerate(jobs):
        incoming[t].append((w,key,n))
        net[t] += n
    levels = list(accumulate(net,initial=0))
    begin = levels.index(min(levels))
    period = len(starts)
    queue = []
    served = split = 0
    for i in range(begin,begin+period):
        t = i%period
        for width,key,n in incoming[t]:
            heappush(queue,(i+width,key,n))
        left = starts[t]
        while queue and left:
            end,key,n = heappop(queue)
            count = min(n,left)
            left -= count
            crossed = not left and crosses[t]
            check(i+1+int(crossed)<=end,"tail deadline")
            split += int(crossed)
            served += count
            if n>count:
                heappush(queue,(end,key,n-count))
    check(not queue and served==sum(n for _,_,n in jobs),"unfinished tail")
    return served,split


def reservations(hz,size,offset=None):
    """Order by original packet. Times in units of 1/scale ns. Both ports use the same colour."""
    groups,carry,_ = schedule(hz,size,offset)
    scale = hz//10
    for k in range(K*hz):
        tick,g = divmod(k,K)
        r = 100*tick+phase(g)
        index = r+shift_for(hz,offset)
        rank = g%25-(12 if g%25>=12 else 0)
        i = index%len(groups)
        check(0<=rank<groups[i],"slot")
        t = (index+scale)*1_000_000 + (carry[i]+rank*size)*8*scale
        check(t+size*8*scale <= (r*1_000_000//scale+8_000_000)*scale,"whole packet")
        yield r*1_000_000//scale,t


if __name__ == "__main__":
    print("hz,offset_ticks,tail_B,head_B,packets,upper_B,packet_B,peak_carry_B,even_blocks,even_split,odd_blocks,odd_split")
    for hz in [60,90]:
        for offset in (0,shift_for(hz,None)):
            bound = cut(hz,offset)
            for size in [440,bound[-1]]:
                groups,carry,(even,odd) = schedule(hz,size,offset)
                print(hz,offset,*bound,size,max(carry),*even,*odd,sep=",")
