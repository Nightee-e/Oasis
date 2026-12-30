"""Whole-packet, one-direction deadline demand for both sides of a region."""
from itertools import accumulate, product
from math import lcm
from pathlib import Path
import runpy

# Clock in ms for fixed batches. Each region also admits arbitrary-phase
# 60 Hz streams, each requiring a complete 160-byte packet within 8 ms.
WIDTHS = sorted(set(range(24, 3001, 3)) | set(range(24, 3001, 50)))  # thirds of ms


def batches(depth, odd, inbound, period, ack):
    hops = (20,24,25,23,22,23,21,22,22,25) if period == 40 else (25,)*10
    reuse = 40 if period == 40 else 50
    for lane, n in enumerate((5-odd, 4+odd)):
        shared = {8: n*10, 9: n*100, 10: n*1000}
        outgoing, incoming = shared.copy(), shared.copy()
        if depth:
            incoming[depth] = 1
        if depth < 6:
            incoming[7] = 9
            outgoing[depth+1] = 10 if depth else 9
        else:
            outgoing[7], incoming[7] = n+1, n
        for down, counts in ((True, outgoing), (False, incoming)):
            for h, volume in counts.items():
                at = sum(hops[:h-1]) + (20*lane if period == 40 else 0)
                span = hops[h-1]
                if down != inbound:
                    yield at % period, span-5, volume*160, period
                else:
                    yield (at+span) % period, reuse-span-5, volume*ack, period
                if not lane:
                    phase = 25*(10-h if down == inbound else 9+h)
                    yield phase, 20, volume*64, 500


def demand(work):
    period = lcm(*(p for _,_,_,p in work))
    starts = {s for at,_,_,p in work for s in range(at, period, p)}
    peak = [0]*1001
    for s in starts:
        due = [0]*1001
        for at, deadline, size, p in work:
            for w in range((at-s) % p + deadline, 1001, p):
                due[w] += size
        peak = list(map(max, peak, accumulate(due)))
    return peak


def capacity(work, offset):
    # Always check the long-run limit as well as every critical short interval.
    used = sum(size*(1000//p) for _,_,size,p in work)
    limit = (125_000_000-used)//(60*160)
    if offset is None:
        base = demand([j for j in work if j[3] != 500])
        feedback = demand([j for j in work if j[3] == 500])
        peak = [x+y for x,y in zip(base, feedback)]
    else:
        peak = demand([((a+offset) % p if p == 500 else a, d, size, p)
                       for a,d,size,p in work])
    for w in WIDTHS:
        block = 160 if w < 60 else 0
        spare = 125_000*w - 3*(peak[w//3]+block)
        limit = min(limit, spare//(3*160*(1+(w-24)//50)))
    return max(-1, limit)


def check_directions(regions):
    """Build the same batches from actual parent/child counts in each region class."""
    model = runpy.run_path(str(Path(__file__).resolve().parents[1]/"research"/"visibility"/"pipeline.py"))
    hops = model["GUARD"]
    observed = {False: set(), True: set()}
    for region, _ in model["equivalent_regions"]():
        profiles = [model["link_profile"](region, direction) for direction in (False, True)]
        for inbound in observed:
            work = []
            for reply, profile in enumerate((profiles[inbound], profiles[not inbound])):
                for lane, counts in enumerate(profile):
                    for i, count in enumerate(counts):
                        if not count:
                            continue
                        at = 20*lane + sum(hops[:i])
                        if reply:
                            work.append(((at+hops[i]) % 40, 35-hops[i], count*64, 40))
                        else:
                            work.append((at % 40, hops[i]-5, count*160, 40))
                        if not lane:
                            work.append((225-25*i if reply else 250+25*i, 20, count*64, 500))
            observed[inbound].add(tuple(sorted(work)))
    for inbound, actual in observed.items():
        assert actual == {tuple(sorted(batches(d,o,inbound,40,64))) for d,o in regions}


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    expected = {(40, 6): (5820, 5824, 6249, 6249), (40, 64): (4995, 4999, 5515, 5514),
                (25, 6): (3239, 3239, 4128, 4128), (25, 64): (-1, -1, 1611, 1611)}
    regions = [(d,o) for d,o in product(range(7), range(2)) if d or o]
    check_directions(regions)
    for (period, ack), wanted in expected.items():
        counts = []
        for phase, inbound in product((None, 14), (False, True)):
            counts.append(min(capacity(list(batches(d,o,inbound,period,ack)), phase)
                              for d,o in regions))
        print(period, ack, counts)
        assert tuple(counts) == wanted
    for inbound in (False, True):
        work = list(batches(1, 0, inbound, 40, 64))
        due = sum(size for at,d,size,p in work if p == 40
                  for t in range(at, 543, p) if t >= 482 and t+d <= 542)
        assert due == 3_330_240 + 640*inbound
        print("region 2, 60 ms, bytes left for 5515 streams",
              7_500_000 - due - 640_000 - 5515*640)
