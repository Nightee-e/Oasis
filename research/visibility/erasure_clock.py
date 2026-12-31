"""Uniform D64 calendar with bounded losses of previously reserved actions.

Times use ninths of a nanosecond. Positions in the guard interval are
unoccupied. No real control protocol, live traffic or permissions are enabled.
"""
import argparse
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from uniform_clock import (ACTION, BYTE, FB, G, MS, PERIOD, TICK, batches, read_table,
                           require, verify)

BURST = 10010*(160+64)
BUDGET = 125000000 - 40*BURST - 2*sum(FB)*64


def bounds(e):
    require(type(e) is int and 0 <= e <= 11, "choose 0..11")
    if e == 0:
        return 306, 448
    # Objective: maximize common high count first, then equal guard bytes.
    cap = min((BUDGET//ACTION-G*(34+e))//45, 40*222//(29+e))
    guard = (BUDGET-ACTION*(G*(34+e)+45*cap))//40
    return cap, guard


def frame_limits(guard):
    # Transfer the sub-packet residue to the next 25 ms frame.
    x = 0
    for j, f in enumerate(FB*2):
        usable = 3125000 - BURST - 64*f - guard - x
        y = (-usable) % ACTION if j < 39 else 0
        busy = (19*125000 - BURST - guard - x)//ACTION
        spare = (usable+y)//ACTION-busy
        yield x, busy, spare, y
        x = y


def allocate(e):
    if e == 0:
        for busy, free in batches():
            yield 0, 0, busy, free
        return
    high, guard = bounds(e)
    h = [len(range(p, high, 4)) for p in range(4)]
    n = [len(range(p, G, 4))-h[p] for p in range(4)]
    remaining = [(34+e)*z for z in n]
    frames = []
    for j, (x, b, a, y) in enumerate(frame_limits(guard)):
        p = j % 4
        total = a-high-h[p]
        if total > sum(n):
            row = n[:]
            row[p] += total-sum(n)
        else:
            row = [total*z//sum(n) for z in n]
            for _ in range(total-sum(row)):
                i = max(range(4), key=lambda k:(total*n[k]-row[k]*sum(n), (k-j) % 4))
                row[i] += 1
        remaining = [z-t for z,t in zip(remaining,row)]
        frames.append((x, b, y, row))

    require(min(remaining) >= 0, "overassigned low groups")
    pools = [[g for g in range(high, G) if g % 4 == p] for p in range(4)]
    for p, ring in enumerate(pools):
        cut = len(ring)//2
        pools[p] = [g for pair in zip(ring[:cut],ring[cut:]) for g in pair] + ring[2*cut:]
    cursor = [0]*4

    def take(bucket, p, m):
        require(0 <= m <= n[p], "one opportunity per group")
        for _ in range(m):
            bucket.append(pools[p][cursor[p] % n[p]])
            cursor[p] += 1

    # Spread the low-tier busy allocations over the four phases.
    initial = remaining[:]
    used = 0
    for j, (x, b, y, row) in enumerate(frames):
        busy, free = [[] for _ in range(4)], [[] for _ in range(5)]
        head = j*high*(29+e)//40
        stop = (j+1)*high*(29+e)//40
        for i in range(head,stop):
            g = i % high
            busy[(g-j) % 4].append(g)
        require(stop-head <= b, "high busy quota")
        parts = [0]*4
        for _ in range(b-(stop-head)):
            used += 1
            p = max((p for p in range(4) if remaining[p]),
                    key=lambda p:used*initial[p]-(initial[p]-remaining[p])*sum(initial))
            remaining[p] -= 1
            parts[p] += 1
        for p in range(4):
            take(busy[(p-j) % 4], p, parts[p])
        for g in range(high):
            r = (g-j) % 4
            free[r].append(g)
            if r == 0:
                free[4].append(g)
        for p, m in enumerate(row):
            r = (p-j) % 4
            if r:
                take(free[r], p, m)
            else:
                late = m//2
                take(free[0], p, m-late)
                take(free[4], p, late)
        yield x, y, busy, free
    require(not any(remaining) and cursor == [(34+e)*z for z in n], "low balance")


def split_free(free, k):
    low = sorted(g for c in (0,4) for g in free[c] if g>=k)
    high = [g for g in free[0] if g<k]
    # Groups shared by both edges have their early copy first and late copy last.
    both = sorted((set(free[0]) & set(free[4])) - set(high))
    single = [g for g in low if g not in both]
    pivot = sum(g < k+4*((G-k)//8) for g in single)
    if k == 306:
        single.sort(key=lambda g: (g//4) % 2)
        pivot = sum((g//4) % 2 == 0 for g in single)
    free[0] = high + both + single[pivot:]
    free[4] = single[:pivot] + both + high

def calendar(e):
    k, guard = bounds(e)
    for j, (x, y, busy, free) in enumerate(allocate(e)):
        split_free(free, k)
        base = j*PERIOD
        t = base+MS+x*BYTE

        def stream(kind, first, count, size):
            nonlocal t
            at = base + (14*MS if kind == "feedback" else 0)
            yield t, kind, first, count, size, at, at+20*MS
            t += size*count*BYTE

        def actions(groups, tick):
            nonlocal t
            at = base+tick*TICK
            for g in groups:
                yield t, "pose", g, 1, ACTION, at, at+8*MS
                t += ACTION*BYTE

        yield from stream("stage", 0, 5000, 160)
        t += guard*BYTE
        for r in range(4):
            if r == 2:
                yield from stream("stage", 5000, 4000, 160)
            yield from actions(busy[r], 16+25*r)
        yield from stream("stage", 9000, 1010, 160)
        yield from stream("ack", 0, 10010, 64)
        before = 3500 if j % 20 == 19 else 0
        for r in range(5):
            if r == 2 and before:
                yield from stream("feedback", 0, before, 64)
            if r == 3:
                yield from stream("feedback", before, FB[j % 20]-before, 64)
                right = base+26*MS+BYTE*(y-ACTION*(len(free[3])+len(free[4])))
                require(t <= right, "frame overflow")
                t = right
            yield from actions(free[r], 116+25*r)
        require(t == base+26*MS+y*BYTE, "frame end")


def offsets(plan):
    # For each group, intersect all [end - nominal - 7ms, start - nominal - 1ms].
    left, right = [0]*G, [999999]*G
    for start, kind, g, _, size, at, _ in plan:
        if kind == "pose":
            left[g] = max(left[g], (start+size*BYTE-at-7*MS+8)//9)
            right[g] = min(right[g], (start-at-MS)//9)
    require(all(l <= r for l,r in zip(left,right)), "phase intersection")
    return [(l+r)//2 for l,r in zip(left,right)]


def shifted(plan, phase_ns):
    for start, kind, g, n, size, at, due in plan:
        extra = 9*phase_ns[g] if kind == "pose" else 0
        yield start, kind, g, n, size, at+extra, due+extra


def build(e):
    plan = list(calendar(e))
    phase_ns = offsets(plan)
    return list(shifted(plan, phase_ns)), phase_ns


def export(plan, phase_ns, stream):
    out = csv.writer(stream, lineterminator="\n")
    out.writerow("period,kind,id,count,cycle,start_ns,shift_ns".split(","))
    for start,kind,g,n,size,at,due in plan:
        require(start % 9 == 0, "fractional start")
        shift = phase_ns[g] if kind == "pose" else 0
        q = at//(100*TICK) if kind == "pose" else 0
        out.writerow((at//PERIOD, "reply" if kind == "ack" else kind,
                      g,n,q,start//9,shift))


def load(stream):
    def rows():
        table = csv.reader(stream)
        header = next(table)
        require(header[-1:] == ["shift_ns"], "last column")
        yield header[:-1]
        for row in table:
            shift = int(row[-1])
            if row[1] == "pose":
                g = int(row[2])
                require(0 <= g < G and phase_ns[g] in (None,shift), "changed phase")
                phase_ns[g] = shift
            else:
                require(shift == 0, "public phase")
            yield row[:-1]

    phase_ns = [None]*G
    raw = list(read_table(rows()))
    require(None not in phase_ns, "absent group")
    return list(shifted(raw, phase_ns)), phase_ns


def impact(seq, e):
    """(one outage tolerance, worst lost run, worst interval), all times ns."""
    cyclic = seq+[(q+90,t+1000000000) for q,t in seq[:e+1]]
    safe = min(cyclic[i+e][1]-t-8*ACTION for i,(_,t) in enumerate(seq)) if e else 0
    runs = max(cyclic[i+e+1][0]-q-1 for i,(q,_) in enumerate(seq))
    gap = max(cyclic[i+e+1][1]-t for i,(_,t) in enumerate(seq))
    return safe, runs, gap


def audit(e, plan, phase_ns):
    high, guard = bounds(e)
    counts, slack, _, baseline = verify(plan, tiers=(high,79+e,34+e), phase_ns=phase_ns)
    require(slack["pose"] >= MS, "too little propagation time")
    # Reserve the gap immediately following the first 5000 stage colours.
    holes = set()
    records = [[] for _ in range(G)]
    for i,(start,kind,g,n,size,at,due) in enumerate(plan):
        if kind == "stage" and g == 0:
            require(n == 5000 and plan[i+1][0]-start-n*size*BYTE >= guard*BYTE, "guard")
            holes.add(at//PERIOD)
        if kind == "pose":
            require(start % 9 == 0, "integer ns")
            records[g].append((at//(100*TICK), start//9+8*ACTION))
    require(holes == set(range(40)), "guard coverage")
    result = [e, high, high*8000000, counts["pose"], guard, slack["pose"]//9]
    for tier, groups in enumerate((records[:high],records[high:])):
        safe, run, gap = zip(*(impact(seq,e) for seq in groups))
        result.extend((min(safe), max(run), baseline[tier]//9, max(gap)))
    return result


HEADER = ("loss,high,high_positions,poses,guard_B,pose_tail_ns,"
          "high_outage_ns,high_misses,high_base_ns,high_gap_ns,"
          "low_outage_ns,low_misses,low_base_ns,low_gap_ns").split(",")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--emit", type=int, choices=range(12))
    group.add_argument("--check", nargs=2, metavar=("E","CSV"))
    args = parser.parse_args()
    if args.emit is not None:
        made, phases = build(args.emit)
        audit(args.emit, made, phases)
        export(made, phases, sys.stdout)
    else:
        out = csv.writer(sys.stdout, lineterminator="\n")
        out.writerow(HEADER)
        if args.check:
            with open(args.check[1], newline="", encoding="ascii") as f:
                out.writerow(audit(int(args.check[0]), *load(f)))
        else:
            for e in range(12):
                out.writerow(audit(e, *build(e)))
