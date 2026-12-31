"""Integer ingress bounds for the frozen 90 Hz, two-lane loopback experiment."""
from heapq import heappop, heappush
from itertools import groupby
from pathlib import Path
from runpy import run_path
from typing import NamedTuple
import csv
import sys

HERE = Path(__file__).resolve().parent
CUT = run_path(str(HERE / "kept_cuts.py"))
K, T, B, NS = (CUT[k] for k in ("K", "T", "B", "NS"))
SECOND = 10**9
CAP = SECOND // (K * 90 // 2)
ORDERS = ("group", "lane", "pooled")
GATES = ("original", "early")
HEADER = "gate order stage_ns reserve_ns group tick budget_ns".split()


class Packet(NamedTuple):
    tick: int
    group: int
    release: int
    due: int  # zero means the input must still be processed but has no mandatory cut


def packets(root, gate):
    phase = (root / "phases.bin").read_bytes()
    if len(phase) != K or phase != bytes(sorted(phase)):
        raise ValueError("expected contiguous phases in group order")
    deadlines = {}
    for x, g, c in CUT["read"](root, gate)[0]:
        n = c * 100 + phase[g]
        # Read by nominal generation, including the service after the seam.
        if x < (100 + n) * B:
            x += T * B
        if not (100 + n) * B <= x < (154 + n) * B:
            raise ValueError("mandatory service age")
        deadlines[c * K + g] = x * 1_000_000 // NS
    if len(deadlines) != {"original": 107430, "early": 106932}[gate]:
        raise ValueError("changed mandatory inputs")
    result = []
    for i in range(90 * K):
        c, g = divmod(i, K)
        n = c * 100 + phase[g]
        release = ((n + 91) * 1_000_000 + 8) // 9
        result.append(Packet(n, g, release, deadlines.get(i, 0)))
    return result


def order(rows, mode):
    """Split by absolute position, never by the index within a simultaneous batch."""
    if mode not in ORDERS:
        raise ValueError("order")
    merged = []
    key = lambda p: (p.due == 0, p.due)
    for _, batch in groupby(rows, lambda p: p.release):
        items = list(batch)
        if mode == "lane":
            for side in (0, 1):
                items[side::2] = sorted(items[side::2], key=key)
        elif mode == "pooled":
            items.sort(key=key)
        merged.extend(items)
    return merged[::2], merged[1::2]


def profile(lane, h, period=SECOND):
    """One warm period, then (packet, stage-one finish, stage-two finish)."""
    if h < 0 or len(lane) * h > period:
        raise ValueError("unstable lane")
    if not lane:
        return
    a = lane[0].release
    for p in lane:
        a = max(p.release, a) + h
    a -= period
    for p in lane:
        a = max(p.release, a) + h
        yield p, a, a + h


def reserve(lanes, h, period=SECOND):
    return min((p.due - b, p.group, p.tick, p.due - p.release)
               for lane in lanes for p, a, b in profile(lane, h, period) if p.due)


def compute(root):
    for gate in GATES:
        raw = packets(root, gate)
        for mode in ORDERS:
            lanes = order(raw, mode)
            for h in (0, 11111, 15000, CAP):
                yield gate, mode, h, *reserve(lanes, h)


def backlog(lanes, h, shift=0, period=SECOND, snap=False):
    """Assign all jobs to periodic launch slots, optionally shifted by a common delay."""
    rows = sorted((p for lane in lanes for p in lane), key=lambda p: (p.release, p.group))
    starts = sorted(a - h for lane in lanes for p, a, b in profile(lane, h, period))
    if any(s < p.release for s, p in zip(starts, rows)):
        raise ValueError("start before release")
    # Cut just before a fresh batch, with no unstarted packet from earlier batches.
    cut = next(i for i, (s, p) in enumerate(zip(starts, rows))
               if s == p.release and (i == 0 or starts[i - 1] < s and rows[i - 1].release < s))
    starts = starts[cut:] + [s + period for s in starts[:cut]]
    if starts[-1] >= starts[0] + period:
        raise ValueError("no clean launch boundary")
    rows = rows[cut:] + [p._replace(release=p.release + period,
                                     due=p.due + period if p.due else 0)
                         for p in rows[:cut]]
    queue = []
    result = []
    j = 0
    ready = {p.release for p in rows} if snap else set()
    for s in starts:
        s += shift
        if snap:
            # Handle ceil-to-ns releases that alternate by a single nanosecond.
            s += int(s + 1 in ready)
            if len(result) >= len(lanes):
                s = max(s, result[-len(lanes)][0] + h)
        while j < len(rows) and rows[j].release <= s:
            p = rows[j]
            heappush(queue, (p.due == 0, p.due, j))
            j += 1
        result.append((s, rows[heappop(queue)[2]]))
    return result


def witness(schedule, h, width):
    """Lower solution and an upper cut valid even for intentionally idle machines."""
    low, i = min((p.due - s - 2 * h, i) for i, (s, p) in enumerate(schedule) if p.due)
    d = schedule[i][1].due
    # Take every possible release cut at this one limiting deadline.
    count = 0
    high = SECOND * 2
    for r, batch in groupby(sorted((p.release for s, p in schedule
                                    if 0 < p.due <= d), reverse=True)):
        count += sum(1 for _ in batch)
        cap = d - r - ((count + width - 1) // width + 1) * h
        if cap < high:
            high, start, size = cap, r, count
    if high < low:
        raise ValueError("cut below achieved slack")
    return low, high, start, d, size


def verify(lanes, plan, h, low, high, start, end, count, period=SECOND):
    """Check feasibility and the upper cut without using the dispatch order or heap."""
    width = len(lanes)
    expected = {(p.tick, p.group): p for lane in lanes for p in lane}
    if len(expected) != len(plan) or len(plan) % width or low > high:
        raise ValueError("packet count or range")
    for i, (s, p) in enumerate(plan):
        old = expected.pop((p.tick, p.group))
        shift = p.release - old.release
        if shift not in (0, period) or p.due != (old.due + shift if old.due else 0):
            raise ValueError("clock changed")
        if s < p.release or p.due and s + 2 * h + low > p.due:
            raise ValueError("insufficient slack")
        prior = plan[i - width][0] - period * (i < width)
        if s < prior + h:
            raise ValueError("worker overlap")
    # Count the original mandatory inputs between the reported limits, even
    # when the limiting interval straddles the nominal second boundary.
    actual = 0
    for lane in lanes:
        for p in lane:
            if p.due:
                first = -((p.release - start) // period)
                last = (end - p.due) // period
                actual += max(0, last - first + 1)
    if count <= 0 or actual < count or high != end - start - ((count + width - 1) // width + 1) * h:
        raise ValueError("invalid upper cut")


def guarded(pool):
    # Force even unscheduled inputs to finish by the first possible optional cut.
    return [[p if p.due else p._replace(due=(p.tick + 154) * 1_000_000 // 9)
             for p in lane] for lane in pool]


def solution(pool, h):
    plan = backlog(pool, h)
    low, high, r, d, count = witness(plan, h, len(pool))
    base, shift, snap = low, 0, False
    if high > low:
        prior = max((s for s, p in plan if s < r), default=plan[-1][0] - SECOND)
        offset = r - prior
        for align in (False, True):
            alt = backlog(pool, h, offset, snap=align)
            trial, bound, rr, dd, n = witness(alt, h, len(pool))
            if trial > low:
                low, shift, snap, plan = trial, offset, align, alt
            if bound < high:
                high, r, d, count = bound, rr, dd, n
            if low == high:
                break
    verify(pool, plan, h, low, high, r, d, count)
    if len(pool) == 2:
        strict = guarded(pool)
        plan = backlog(strict, h, shift, snap=snap)
        verify(strict, plan, h, low, high, r, d, count)
    return (base, shift, low, high, r, d, count, int(snap)), plan


def cuts(root):
    for gate in GATES:
        lanes = order(packets(root, gate), "group")
        for name, pool in (("even", lanes[:1]), ("odd", lanes[1:]), ("both", lanes)):
            for h in (11111, 15000, CAP):
                yield gate, name, h, *solution(pool, h)[0]


def cold_plan(root, gate):
    """Four seconds of synthetic work, grouped by launch order across both lanes."""
    rows = packets(root, gate)
    summary, plan = solution(order(rows, "group"), CAP)
    low = summary[2]
    seen = bytearray(360 * K)
    end = [0, 0]
    for lap in range(-1, 4):
        for i, (s, p) in enumerate(plan):
            c = p.tick // 100
            original = rows[c * K + p.group]
            c += 90 * (lap + (p.release - original.release) // SECOND)
            if not 0 <= c < 360:
                continue
            key = c * K + p.group
            lane = i % 2
            r, launch, due = (x + lap * SECOND for x in (p.release, s, p.due))
            if seen[key] or launch < max(end[lane], r) or launch + 2 * CAP + low > due:
                raise ValueError("invalid cold expansion")
            seen[key] = 1
            end[lane] = launch + CAP
            yield lane, c, p.group, r, launch, due
    if not all(seen):
        raise ValueError("missing input")


def lower(allowances, k):
    """At least one of k unknown strictly late packets reached this elapsed time."""
    if not 0 <= k <= len(allowances):
        raise ValueError("late count")
    return sorted(allowances)[k - 1] + 1 if k else 0


def scan(root, files):
    schedules = [packets(root, gate) for gate in GATES]
    for path in files:
        with path.open(newline="", encoding="ascii") as f:
            for r in csv.DictReader(f):
                g, first, prep, count, missing = (int(r[k]) for k in
                    ("w_group", "w_first", "prep", "w_late_input", "w_unselected"))
                if not (0 <= g < K and 0 <= first <= 270 and prep in (0, 1)):
                    raise ValueError("reported 90-generation window")
                seq = [schedules[prep][c % 90 * K + g] for c in range(first, first + 90)]
                allowance = [p.due - p.release for p in seq if p.due]
                if len(allowance) + missing != 90:
                    raise ValueError("window and clock disagree")
                yield (path.name, int(r["trial"]), prep, int(r["mode"]), g, first, count,
                       lower(allowance, count))


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, lineterminator="\n")
    if len(sys.argv) == 2:
        writer.writerow(HEADER)
        writer.writerows(compute(Path(sys.argv[1])))
    elif len(sys.argv) == 4 and sys.argv[1] == "--plan" and sys.argv[3] in GATES:
        writer.writerow("lane cycle group sample_ns start_ns target_ns".split())
        writer.writerows(cold_plan(Path(sys.argv[2]), sys.argv[3]))
    elif len(sys.argv) == 3 and sys.argv[1] == "--backlog":
        writer.writerow("gate lanes stage_ns base_ns shift_ns low_ns high_ns start_ns end_ns count snap".split())
        writer.writerows(cuts(Path(sys.argv[2])))
    elif len(sys.argv) >= 4 and sys.argv[1] == "--windows":
        writer.writerow("file trial prep mode group first late_input ready_lower_ns".split())
        writer.writerows(scan(Path(sys.argv[2]), map(Path, sys.argv[3:])))
    else:
        raise SystemExit("ingress_order.py KEPT | --backlog KEPT | --plan KEPT original/early | --windows KEPT CSV ...")
