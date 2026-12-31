"""Integral D64 virtual port, 1 Gbit/s. Time is in ninths of a ns."""
import argparse
import csv
import sys
from collections import Counter

MS = 9_000_000
TICK = MS // 9
BYTE = 72
PERIOD = 25*MS
G = 1250
HIGH = 306
ACTION = 596
EXTRA_NS = 3584
FB = (5000, 500, 50) + (10,)*14 + (50, 500, 5000)


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def low_count(j, p, wide):
    if j % 20 in (0, 19):
        if j % 4 == p:
            return 0
        return 100 if p in (0, 3) else 110
    if j % 4 != p:
        return 236
    if j % 20 in (1, 18):
        return 108 if wide else 112
    return 152 if p in (0, 3) else (154 if wide else 153)


def batches(low=True, wide=False):
    """Busy relative phases 0..3, then free relative phases 0..4."""
    rings = [[g for g in range(HIGH, G) if g % 4 == p] for p in range(4)]
    cursor = [0]*4
    for j in range(40):
        busy = [[] for _ in range(4)]
        free = [[] for _ in range(5)]
        for g in range(HIGH):
            r = (g-j) % 4
            if (29*j + (40*g)//HIGH) % 40 < 29:
                busy[r].append(g)
            free[r].append(g)
            if r == 0:
                free[4].append(g)
        if low:
            for p, ring in enumerate(rings):
                r = (p-j) % 4
                n = low_count(j, p, wide)
                for k in range(n):
                    dest = 4 if r == 0 and k >= n//2 else r
                    free[dest].append(ring[cursor[p] % len(ring)])
                    cursor[p] += 1
        yield busy, free
    require(not low or cursor == [34*236]*4, cursor)


def blocks(extra_ns=0, low=True, size=ACTION):
    """Yield (start, kind, first colour, count, size, nominal, deadline).
    A run with count > 1 contains consecutive *whole* matching colours.
    """
    for j, (busy, free) in enumerate(batches(low, size > ACTION)):
        base = j*PERIOD
        clock = base + MS + 9*extra_ns

        def public(kind, first, count, size, offset=0):
            nonlocal clock
            at = base+offset*MS
            yield clock, kind, first, count, size, at, at+20*MS
            clock += count*size*BYTE

        def send(sets, start):
            nonlocal clock
            for r in sets:
                at = base + (start+25*r)*TICK
                for g in sets[r]:
                    yield clock, "pose", g, 1, size, at, at+8*MS
                    clock += size*BYTE

        yield from public("stage", 0, 5000, 160)
        yield from send({r: busy[r] for r in (0, 1)}, 16)
        yield from public("stage", 5000, 4000, 160)
        yield from send({r: busy[r] for r in (2, 3)}, 16)
        yield from public("stage", 9000, 1010, 160)
        yield from public("ack", 0, 10010, 64)
        clock = base + 20*MS
        yield from send({r: free[r] for r in (0, 1, 2)}, 116)
        yield from public("feedback", 0, FB[j % 20], 64, 14)
        clock = base + 26*MS - size*BYTE*(len(free[3])+len(free[4]))
        yield from send({r: free[r] for r in (3, 4)}, 116)


def packets(plan):
    for start, kind, first, n, size, at, due in plan:
        for k in range(n):
            yield start+k*BYTE*size, kind, first+k, size, at, due


def verify(plan, extra_ns=0, tighten_ns=0, low=True, charge=ACTION, *, tiers=None, phase_ns=None):
    """Independently decode every packet and close the cyclic boundary."""
    require(min(extra_ns, tighten_ns) >= 0, "negative budget")
    if phase_ns is None:
        phase_ns = [0]*G
    require(len(phase_ns) == G and all(type(x) is int and 0 <= x < 1000000
                                       for x in phase_ns), "phase offsets")
    delay, advance = MS+9*extra_ns, 9*tighten_ns
    last, first = None, None
    times = [[] for _ in range(G)]
    next_id = Counter()
    counts = Counter()
    slack = {}
    for start, kind, c, size, at, due in packets(plan):
        end = start+size*BYTE
        if first is None:
            first = start
        require(last is None or start >= last, ("overlap", start, last))
        last = end
        require(start >= at+delay and end <= due-advance, (kind, c, at, start, end, due))
        counts[kind] += 1
        slack[kind] = min(slack.get(kind, 1000*MS), due-end-advance)
        if kind == "pose":
            require(0 <= c < G and size == charge and due == at+8*MS, "pose")
            q, rem = divmod(at-9*phase_ns[c]-(16+25*(c % 4))*TICK, 100*TICK)
            require(not rem and 0 <= q < 90, (c, at, q))
            times[c].append((q, end))
        else:
            j, off = divmod(at, PERIOD)
            require(0 <= j < 40 and due == at+20*MS, "public period")
            require(kind in ("stage", "ack", "feedback"), kind)
            require(off == (14*MS if kind == "feedback" else 0), "public phase")
            require(size == (160 if kind == "stage" else 64), "size")
            require(c == next_id[j,kind], ("colour", kind, c))
            next_id[j,kind] += 1
    require(first is not None and last <= first+1000*MS, "cyclic overlap")
    for j in range(40):
        for name in ("stage", "ack", "feedback"):
            n = FB[j % 20] if name == "feedback" else 10010
            require(next_id[j,name] == n, ("public count", j, name))
    misses = [Counter(), Counter()]
    waits = [0, 0]
    high, top, base = (HIGH, 79, 34 if low else 0) if tiers is None else tiers
    require(0 <= high <= G and 0 <= base <= top <= 90, "tier counts")
    for g, seq in enumerate(times):
        tier = int(g >= high)
        expected = (top, base)[tier]
        require(len(seq) == expected, (g, len(seq)))
        if not seq:
            continue
        after = seq[1:] + [(seq[0][0]+90, seq[0][1]+1000*MS)]
        gaps = [b-a-1 for (a,_), (b,_) in zip(seq, after)]
        require(min(gaps) >= 0, (g, "repeated or reversed sample"))
        misses[tier][max(gaps)] += 1
        waits[tier] = max(waits[tier], max(b-a for (_,a), (_,b) in zip(seq, after)))
    return dict(counts), dict(slack), misses, waits


def read_table(rows):
    """Decode Windows dual_slots.rs CSV without trusting its clock or totals."""
    it = iter(rows)
    require(next(it, None) == "period,kind,id,count,cycle,start_ns".split(","), "columns")
    for j, kind, c, n, sample, start in it:
        j, c, n, sample, start = map(int, (j, c, n, sample, start))
        require(0 <= j < 40 and 0 < n <= 10010, "batch")
        if kind == "pose":
            require(n == 1, "pose count")
            at = (100*sample+16+25*(c % 4))*TICK
            require(at//PERIOD == j, "sample period")
            yield 9*start, kind, c, n, ACTION, at, at+8*MS
        else:
            kind = "ack" if kind == "reply" else kind
            require(sample == 0, "public sample")
            at = j*PERIOD + (14*MS if kind == "feedback" else 0)
            yield 9*start, kind, c, n, 160 if kind == "stage" else 64, at, at+20*MS


def write_table(out, plan):
    out.writerow("period,kind,id,count,cycle,start_ns".split(","))
    for start, kind, c, n, _, at, _ in plan:
        sample = at//(100*TICK) if kind == "pose" else 0
        out.writerow([at//PERIOD, "reply" if kind == "ack" else kind, c, n, sample, start//9])


def cuts():
    """One real port. At most how many complete batches fit the critical windows?"""
    burst = (160+64)*10010
    slots = (19*MS-burst*BYTE)//(ACTION*BYTE)
    groups = 40*slots//29
    extra_ns = (19*MS-(burst+slots*ACTION)*BYTE)//9
    fixed = 40*burst + 4*5560*64
    floor = (125000000-fixed-HIGH*79*ACTION)//((G-HIGH)*ACTION)
    window = (638*TICK-(3*burst+2*5000*64)*BYTE)//(ACTION*BYTE)
    needed = 6*HIGH - (11*HIGH-37*(HIGH-slots)) + G-HIGH
    return slots, groups, extra_ns, floor, window, needed


def summary(out, label, plan, delay=0, advance=0, low=True, charge=ACTION):
    counts, slack, misses, waits = verify(plan, delay, advance, low, charge)
    out.writerow([label, charge, delay, advance, sum(counts.values()), counts["pose"],
                  *(slack[k] for k in ("stage", "ack", "feedback", "pose")),
                  misses[0][1], *(misses[1][n] for n in (4, 5, 6)), *waits])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emit", action="store_true", help="write the nominal Mac calendar")
    parser.add_argument("--check", help="verify an exported calendar at J1")
    args = parser.parse_args()
    output = csv.writer(sys.stdout, lineterminator="\n")
    if args.emit:
        write_table(output, blocks())
    else:
        output.writerow(("plan,bytes,delay_ns,advance_ns,packets,pose,stage_slack_ninth_ns,"
                         "ack_slack_ninth_ns,feedback_slack_ninth_ns,pose_slack_ninth_ns,high_miss1,"
                         "low_miss4,low_miss5,low_miss6,high_gap_ninth_ns,low_gap_ninth_ns").split(","))
        if args.check:
            with open(args.check, newline="", encoding="utf-8") as source:
                summary(output, "external", read_table(csv.reader(source)))
        else:
            summary(output, "zero", blocks(low=False), low=False)
            summary(output, "base", blocks())
            for shift in (0, EXTRA_NS//2, EXTRA_NS):
                summary(output, "tight", blocks(shift), shift, EXTRA_NS-shift)
            for charge in (597, 598):
                margin = (19*125000-2242240-222*charge)*8
                summary(output, "wide", blocks(margin, size=charge), margin, charge=charge)
