"""T: synchronous endpoint reservations for a 60 or 90 Hz pose stream per colour."""
from collections import defaultdict, deque
from heapq import heappop, heappush
from itertools import accumulate, product
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ports = runpy.run_path(str(HERE.parent/"research"/"visibility"/"port_calendar.py"))
PHASES = 100                  # samples recur every 100 ticks
BLOCK = 320                   # complete tail packets of a single type


def work(ack, guard, hz):
    """Shift origin to the latest ready time, keeping the original deadlines."""
    scale = hz//10
    ticks = PHASES*hz
    source, groups = ports["parts"]("T", ack, guard)
    high = [source[(i//scale+guard) % 1000] if i%scale == 0 else 0 for i in range(ticks)]
    tails = []
    stops = {ticks-1}
    for group in groups:
        batches = []
        for j in group:
            t = scale*((j.release-guard) % 1000)
            width = scale*(j.deadline-j.release)
            per_block = BLOCK//j.size
            blocks = (j.count+per_block-1)//per_block
            batches.append((t, width, blocks))
            stops.add((t+width-1) % ticks)
        tails.append(batches)
    return high, tails, stops


def limits(data, budget, size, k):
    """Conservative interval bounds. Exact cyclic replay checks every emitted plan."""
    high, tails, stops = data
    ticks = len(high)
    spare = [budget-h-BLOCK*(i in stops) for i,h in enumerate(high)]
    prefix = list(accumulate(spare*2, initial=0))
    for i, amount in enumerate(spare):
        yield i, 1, (amount-BLOCK)//size
    for i in sorted({t for jobs in tails for t,_,_ in jobs}):
        ends = defaultdict(lambda: [0,0])
        for parity, jobs in enumerate(tails):
            for tick,width,count in jobs:
                length = (tick-i) % ticks + width
                if length <= ticks:
                    ends[length][parity] += count*BLOCK
        a = b = 0
        for length,(x,y) in sorted(ends.items()):
            a, b = a+x, b+y
            cap = (prefix[i+length]-prefix[i]-max(a,b)-2*BLOCK)//size
            # At most one carry-over deadline window can precede this interval.
            if cap < k*((length+8*(ticks//1000)-2+PHASES)//PHASES):
                yield i, length, cap


def solve(period, edges, window, k, peak, margin=0):
    """Integer difference constraints. The final PHASES nodes count releases."""
    cycles = period//PHASES
    graph = [[] for _ in range(period+PHASES)]
    for i in range(period):
        graph[i].append(((i-1)%period, k*cycles if i == 0 else 0))
        graph[period+i%PHASES].append((i, k*(i//PHASES)))
        j = i-window+1
        # X(i) >= Y(j) + margin, with X and Y counting strictly earlier ticks.
        graph[i].append((period+j%PHASES, -k*(j//PHASES)-margin))
    for i in range(PHASES):
        graph[period+i].append((period+(i-1)%PHASES, k if i == 0 else 0))
        graph[period+i].append((period+(i+1)%PHASES, peak-k if i == PHASES-1 else peak))
    for i,width,cap in edges:
        carry, end = divmod(i+width, period)
        graph[i].append((end, cap-carry*k*cycles))
    x = [k*((i+PHASES-1)//PHASES) for i in range(period)] + [0]+[k]*(PHASES-1)
    lower = [k*((i-window+1)//PHASES) for i in range(period)] + [0]*PHASES
    queue = deque(range(len(graph)))
    pending = [True]*len(graph)
    while queue:
        i = queue.popleft()
        pending[i] = False
        for j, weight in graph[i]:
            bound = x[i]+weight
            if bound >= x[j]:
                continue
            if bound < lower[j]:
                return None
            x[j] = bound
            if not pending[j]:
                queue.append(j)
                pending[j] = True
    return x[:period], x[period:]


def generate(ack, guard, hz, budget, size, k):
    data = work(ack, guard, hz)
    ticks = hz*PHASES
    window = (8-guard)*(hz//10)
    edges = list(limits(data, budget, size, k))
    # Among feasible solutions minimize the largest simultaneous sampling batch.
    lo, hi = (k-1)//PHASES, k
    while hi-lo > 1:
        mid = (lo+hi)//2
        if solve(ticks, edges, window, k, mid) is None:
            lo = mid
        else:
            hi = mid
    x, y = solve(ticks, edges, window, k, hi)
    slots = [b-a for a,b in zip(x, x[1:]+[x[0]+hz*k])]
    samples = [b-a for a,b in zip(y, y[1:]+[k])]
    return dict(ack=ack, guard=guard, hz=hz, budget=budget, size=size, k=k,
                first=x[0], samples=samples, slots=slots)


def replay(room, jobs):
    """Run complete blocks in deadline order from an empty point on the circle."""
    period = len(room)
    incoming = defaultdict(list)
    net = [-n for n in room]
    for index,(tick,width,count) in enumerate(jobs):
        incoming[tick].append((width,index,count))
        net[tick] += count
    levels = list(accumulate(net, initial=0))
    origin = levels.index(min(levels))
    queue = []
    sent = 0
    for i in range(origin, origin+period):
        t = i%period
        for width,index,count in incoming[t]:
            heappush(queue, (i+width, i, index, count))
        left = room[t]
        while queue:
            end, start, index, count = heappop(queue)
            assert start <= i < end, (start, i, end)
            take = min(count, left)
            left -= take
            sent += take
            if take < count:
                heappush(queue, (end, start, index, count-take))
                break
    assert not queue and sent == sum(n for _,_,n in jobs)
    return sent


def verify(row):
    """Rebuild the joint calendar without trusting the search constraints."""
    k, guard = row["k"], row["guard"]
    hz = row["hz"]
    ticks = hz*PHASES
    high, tails, stops = work(row["ack"], guard, hz)
    slots, samples = row["slots"], row["samples"]
    assert len(slots) == ticks and len(samples) == PHASES
    assert all(type(n) is int and n >= 0 for n in slots+samples)
    assert sum(slots) == hz*k and sum(samples) == k > 0
    phases = [t for t,n in enumerate(samples) for _ in range(n)]
    room = []
    carry, ordinal = 0, row["first"]
    for i,n in enumerate(slots):
        if n:
            last = ordinal+n-1
            ready = (last//k)*PHASES + phases[last%k]
            oldest = (ordinal//k)*PHASES + phases[ordinal%k]
            assert ready <= i and i+1-oldest <= (8-guard)*(hz//10)
        ordinal += n
        # First repay the previous block, then poses and upper layers.
        free = row["budget"] - carry - row["size"]*n - high[i]
        assert free >= 0
        blocks = (free + (0 if i in stops else BLOCK-1))//BLOCK
        carry = max(0, blocks*BLOCK-free)
        assert carry < BLOCK and (not carry or i not in stops)
        room.append(blocks)
    assert not carry
    return [replay(room, jobs) for jobs in tails]


def settings():
    # One tick is 1/(100*hz) s. Use the greatest integral tick capacity below 1 Gbit/s.
    for ack, guard in product((6,64), (0,1)):
        k = ((8524,8522) if ack == 6 else (7009,7001))[guard]
        budget = (23195,23200)[guard] if ack == 6 else 25618
        yield ack, guard, 60, 20833, 160, k
        yield ack, guard, 60, budget, 160, 10000
        yield ack, guard, 60, 20833, 136 if ack == 6 else 112, 10000
        budget90 = ((9834,9992) if ack == 6 else (11322,11499))[guard]
        yield ack, guard, 90, budget90, 48, 10000
        yield ack, guard, 90, 13888, 90 if ack == 6 else 74, 10000


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    if sys.argv[1:] == ["--jsonl"]:
        for setting in settings():
            row = generate(*setting)
            verify(row)
            print(json.dumps(row, separators=(",", ":")), flush=True)
    else:
        records = (HERE/"paired-slots.jsonl").read_text(encoding="utf-8").splitlines()
        assert len(records) == len(list(settings()))
        for setting, row in zip(settings(), map(json.loads, records)):
            assert tuple(row[f] for f in ("ack","guard","hz","budget","size","k")) == setting
            print(*setting, "peak samples", max(row["samples"]), "blocks", verify(row))
