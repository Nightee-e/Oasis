"""Independent path masks and display timing lower bounds for Windows O/M/T and T/J."""
from collections import Counter
from pathlib import Path
from fractions import Fraction as F
import json

BASE = Path(__file__).resolve().parents[2] / "analysis"
MS, STEP, LIMIT = 1_000_000, 25_000_000, 50_000_000
TIMING = ("O1 O2 T2 M1 T1 M2", "O2 M1 O1 M2 T2 T1", "M1 M2 O2 T1 O1 T2",
          "M2 T1 M1 T2 O2 O1", "T1 T2 M2 O1 M1 O2", "T2 O1 T1 O2 M2 M1")
PAUSE = ("T0 J0 J1 T1", "J0 T1 T0 J1", "T1 J1 J0 T0", "J1 T0 T1 J0")


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def plan(table, swap):
    result = {}
    for j in range(200):
        lane = (j % 2) ^ swap
        if table == "O":
            g = 8*(j//2)//5 + j%2
        else:
            g = 4*j//5
        wait = 20*j-25*g if table == "T" else (0, 10, 10, 0, 0)[j % 5] if table == "J" else 0
        result[g, lane] = wait*MS
    return result


def read(batch):
    rows = list(map(json.loads, (BASE/(batch+"-observations.jsonl")).read_text().splitlines()))
    order = PAUSE if batch == "pause" else TIMING
    expected = [(i+1, name) for i, cases in enumerate(order) for name in cases.split()]
    need(len(rows) == len(expected), "batch size")
    for row, (i, name) in zip(rows, expected):
        table = row["stage_table"]
        stop = row.get("stage_pause_relay")
        cap = 1 + int(row["stage_two_pending"])
        label = table + str(int(stop is not None) if batch == "pause" else cap)
        need((i, name) == (row["trial"], label) and row["stage_swap"] == (i%2 == 0), "order")
        need(row["stage_one_pending"] == (cap == 1) and row["stage_rate"] == 50, "load")
        if batch == "pause":
            need(stop in (None, (61, 62, 62, 61)[i-1]) and cap == 1, "paused route")
        else:
            need(stop is None, "unexpected pause")
        yield label, row


def minimum_age(rows, gap=40*MS):
    """Earliest possible bound on age at every write, with full hindsight over timely reads.

    Rows are (generation, first usable absolute read). Return a maximum and a witness pair.
    """
    best = None
    lowest = None
    for i, (g, at) in enumerate(rows):
        low = g*STEP-i*gap, g
        lowest = low if lowest is None else min(lowest, low)
        candidate = at-i*gap-lowest[0], lowest[1], g
        best = candidate if best is None else max(best, candidate)
    return best


def audit(row):
    slots = plan(row["stage_table"], int(row["stage_swap"]))
    stop = row.get("stage_pause_relay")
    capacity = 1 + int(row["stage_two_pending"])
    omits = {(g, k): (hop, stamp) for g, k, hop, stamp in row["stage_omissions_ns"]}
    need(len(omits) == len(row["stage_omissions_ns"]), "multiple omissions")
    times = row["stage_path_ns"]
    admit = row["stage_admission_ns"]
    need(len(times) == len(admit) == 160, "length")
    hits, late, unsent, paused = set(), set(), set(), set()
    for g, pair in enumerate(times):
        need(len(pair) == len(admit[g]) == 2, "two lanes")
        for k, p in enumerate(pair):
            key = g, k
            mark = admit[g][k]
            need((key in slots) == (p is not None) == (mark is not None), "planned slot")
            if p is None:
                continue
            call, relay, send, seen, reply, _ = p
            at, occupied = mark
            need(slots[key] <= at and 0 <= occupied <= capacity, "admission")
            skipped = omits.pop(key, None)
            need((call is None) == (occupied == capacity), "limit")
            if call is None:
                need(p == [None]*6 and skipped and skipped[0] == 0, "source omission")
                unsent.add(key)
                continue
            need(at <= call <= relay <= reply, "first leg")
            if 24 <= g < 40 and k+61 == stop:
                need(skipped and skipped[0] == 2 and send is None and seen is None, "withdrawal")
                paused.add(key)
            else:
                if send is None:
                    need(skipped and skipped[0] == 1 and skipped[1] > LIMIT and seen is None, "expiry")
                else:
                    need(not skipped and relay <= send <= LIMIT and send <= seen, "second leg")
                (hits if seen is not None and seen <= LIMIT else late).add(key)
    need(not omits and len(slots) == len(hits)+len(late)+len(unsent)+len(paused) == 200, "volume")
    mask = [sum(1 << k for k in (0, 1) if (g, k) in hits) for g in range(160)]
    reads = [(g, STEP*g + min(times[g][k][3] for k in (0, 1) if (g, k) in hits))
             for g in range(160) if mask[g]]
    pairs = [x|y for x, y in zip(mask, mask[1:])]
    c = Counter(copies=len(hits), duplicate=mask.count(3), timely=len(reads),
                covered=pairs.count(3), empty=pairs.count(0),
                busy=len(unsent), paused=len(paused), late=len(late))
    need(c["timely"] == c["copies"] - c["duplicate"], "deduplication")
    pause_pairs = pairs[24:39]
    c.update(before=sum(bool(x) for x in mask[:24]), during=sum(bool(x) for x in mask[24:40]),
             after=sum(bool(x) for x in mask[40:]), lost=pause_pairs.count(0),
             both=pause_pairs.count(3))
    resumed = None
    if stop is not None:
        k = stop-61
        c["upstream"] = sum((g, k) in unsent for g in range(24, 40))
        need(c["upstream"]+len(paused) == 10, "unaccounted planned pauses")
        resumed = min((((g-40)*STEP+times[g][k][3], g) for g in range(40, 160)
                       if (g, k) in hits), default=None)
    cut = [(g, t) for g, t in reads if 23 <= g <= 40]
    counter = [(g, g*STEP+LIMIT) for g, t in cut]
    return c, resumed, minimum_age(cut), minimum_age(counter), {j for j in range(24, 39) if not pairs[j]}


def reads_in(row, begin=23, end=41):
    """Absolute receiver times. Deduplicate on the earliest timely copy only."""
    out = []
    for g in range(begin, end):
        valid = [p[3] for p in row["stage_path_ns"][g]
                 if p and p[3] is not None and 0 <= p[3] <= LIMIT]
        if valid:
            out.append((g, g*STEP+min(valid)))
    return out


def minimum_gap(reads, age=70*MS):
    """Given a uniform write-age limit, return exact gap and a witness."""
    if any(t-g*STEP > age for g, t in reads):
        raise ValueError("read alone exceeds the age limit")
    return max(((F(max(0, t-h*STEP-age), i-j), h, g)
                for i, (g, t) in enumerate(reads) for j, (h, _) in enumerate(reads[:i])),
               default=(F(0), None, None))


def schedule(reads, age, gap):
    """Latest feasible ordered writes, including all usable generations."""
    writes = []
    for g, t in reads:
        write = min(g*STEP+age, writes[-1]+gap) if writes else g*STEP+age
        if write < t:
            return None
        writes.append(write)
    return writes


def repairs(reads, optional, age=70*MS, gap=F(400*MS, 9)):
    """Minimum inserted reads at original deadlines, or None. Existing reads are mandatory."""
    fixed = dict(reads)
    if not reads or any(g in fixed or not reads[0][0] < g < reads[-1][0] for g in optional):
        raise ValueError("only internal, missing generations may be proposed")
    states = {0: (reads[0][0]*STEP+age, ())}
    if states[0][0] < reads[0][1]:
        return None
    for g in sorted((set(fixed) | set(optional)) - {reads[0][0]}):
        add = g not in fixed
        nxt = states.copy() if add else {}
        for cost, (prev, path) in states.items():
            last = min(g*STEP+age, prev+gap)
            if last < fixed.get(g, g*STEP+LIMIT):
                continue
            candidate = last, path+((g,) if add else ())
            if cost+add not in nxt or nxt[cost+add][0] < last:
                nxt[cost+add] = candidate
        states = nxt
    return states[min(states)][1] if states else None


def playback(row):
    reads = reads_in(row)
    gap = F(400*MS, 9)
    age, i, j = minimum_age(reads, gap)
    spacing, h, g = minimum_gap(reads)
    need(schedule(reads, age, gap) is not None and schedule(reads, 70*MS, spacing) is not None,
         "witness not tight")
    stop = row["stage_pause_relay"]
    slots = plan(row["stage_table"], row["stage_swap"])
    missing = [v for v in range(max(24, reads[0][0]+1), min(40, reads[-1][0]))
               if v not in dict(reads) and any((v, k) in slots and k+61 != stop for k in (0, 1))]
    return (age, i, j), (spacing, h, g), repairs(reads, missing)

def main():
    for batch in ("timing", "pause"):
        groups = {}
        for label, row in read(batch):
            counts, resumed, lower, deadline, holes = audit(row)
            groups.setdefault(label, Counter()).update(counts)
            if resumed is not None:
                a, d, extra = playback(row)
                print("four frames: age, interval, inserts", float(a[0]/MS), a[1:],
                      float(d[0]/MS), d[1:], extra)
                print(label, row["trial"], "timely", counts["during"], "holes", sorted(holes),
                      "first", resumed[1], resumed[0]/MS, "age", lower[0]/MS,
                      lower[1:], "deadline only", deadline[0]/MS, deadline[1:])
        for label in sorted(groups):
            print(batch, label, dict(groups[label]))


if __name__ == "__main__":
    main()
