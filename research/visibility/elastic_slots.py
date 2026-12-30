"""Keep the uniform samples. Move only their simultaneous two-port service opportunities."""
from collections import Counter, deque
from itertools import accumulate
from pathlib import Path
from runpy import run_path

HERE = Path(__file__).resolve().parent
m = run_path(str(HERE/"smooth_slots.py"))
K, BLOCK, check = m["K"],m["BLOCK"],m["check"]
# Hz, integral B per tick, B per batch
CASES = [(60,20833,811),(60,20833,856),(60,20833,867),(60,20209,811),
         (90,13888,578),(90,16542,811)]


def samples(t):
    """Number of batches strictly before tick t. Applies to negative t as well."""
    return (25*t)//2


def pressure(data):
    high,tails = data
    period = len(high)
    prefix = list(accumulate(high*2,initial=0))
    for parity,jobs in enumerate(tails):
        for start in sorted({t for t,_,_ in jobs}):
            by_length = Counter()
            for t,w,n in jobs:
                length = (t-start)%period+w
                if length<=period:
                    by_length[length] += n*BLOCK
            required = 0
            for length,x in sorted(by_length.items()):
                required += x
                yield parity,start,length,required+prefix[start+length]-prefix[start]


def lower(hz,budget,size,width):
    """Return a window that independently excludes a smaller service horizon."""
    high,tails,_ = m["streams"](hz)
    for parity,i,w,fixed in pressure((high,tails)):
        demand = max(0,samples(i+w-width+2)-samples(i))
        if fixed+size*demand>w*budget:
            return parity,i,w,fixed,demand
    raise ValueError("no certificate for width minus one")


def plan(hz,budget,size):
    high,tails,_ = m["streams"](hz)
    period = len(high)
    limit = 7*(hz//10)
    drain = 482*(hz//10) if (hz,budget,size)==(60,20209,811) else 0
    check(hz*K*size+sum(high)+max(sum(n*BLOCK for t,w,n in jobs)
          for jobs in tails)<=budget*period,"mean")
    edges = [[] for _ in range(period)]
    for i,h in enumerate(high):
        edges[i].append(((i-1)%period,K*hz if i==0 else 0))
        edges[i].append(((i+1)%period,(budget-h-BLOCK+1)//size-(K*hz if i+1==period else 0)))
    for _,i,w,need in pressure((high,tails)):
        laps,j = divmod(i+w,period)
        # Leave a block at both ends and at the cycle cut. In the tight 59 ms
        # interval explicitly drain instead. Replay validates the actual carry.
        extra = 0 if drain and i==drain and w==354 else 3*BLOCK
        edges[i].append((j,(w*budget-need-extra)//size-laps*K*hz))
    x = [samples(i) for i in range(period)]
    queue = deque(range(period))
    pending = [True]*period
    while queue:
        i = queue.popleft()
        pending[i] = False
        for j,c in edges[i]:
            if x[j]>x[i]+c:
                x[j] = x[i]+c
                check(x[j]>=samples(j-limit+1),"deadline")
                if not pending[j]:
                    pending[j] = True
                    queue.append(j)
    groups = [b-a for a,b in zip(x,x[1:]+[x[0]+K*hz])]
    check(min(groups)>=0 and sum(groups)==K*hz,"count")
    _,carry,tail = m["build"](high,tails,groups,budget,size,drain)
    width = next(w for w in range(1,limit+1)
                 if all(x[i]>=samples(i-w+1) for i in range(period)))
    return x[0],groups,carry,tail,width


def times(hz,budget,size,plan_data):
    """Return reservations as (nominal_ns, start_numerator, finish_numerator, denominator).
    At the integral tick rate, a byte takes 1e6 / (budget*scale) ns.
    """
    first,groups,carry,_,width = plan_data
    ordinal = first
    scale = hz//10
    den = budget*scale
    entries = [None]*(K*hz)
    for tick,n in enumerate(groups):
        for j in range(n):
            lap,k = divmod(ordinal,len(entries))
            gen,g = divmod(k,K)
            sample = 100*gen+m["phase"](g)
            service = tick-lap*len(groups)
            check(sample<=service<sample+width,"reservation")
            at = ((service+scale)*budget+carry[tick]+j*size)*1_000_000
            end = at+size*1_000_000
            nominal = sample*1_000_000//scale
            check(entries[k] is None and end<=(nominal+8_000_000)*den,"sample deadline")
            entries[k] = nominal,at,end,den
            ordinal += 1
    check(None not in entries,"coverage")
    return entries


def results():
    for hz,budget,size in CASES:
        p = plan(hz,budget,size)
        first,groups,carry,(even,odd),width = p
        times(hz,budget,size,p)
        yield [hz,budget,size,budget*hz*800,width,first,max(groups),max(carry),*even,*odd,
               *lower(hz,budget,size,width)]


if __name__=="__main__":
    print("hz,tick_B,packet_B,bit_s,width,first,peak,carry_B,even,even_split,odd,odd_split,parity,start,length,fixed_B,need_if_shorter")
    for row in results():
        print(*row,sep=",",flush=True)
