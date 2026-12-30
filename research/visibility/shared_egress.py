"""Periodic stage/response/feedback and sporadic friends at one local port.

All durations are integer thirds of a millisecond except for hop budgets in ms.
Packets within a batch are individually schedulable. Only synthetic data.
"""
from collections import defaultdict
from fractions import Fraction as F
from functools import lru_cache
from math import lcm
from pathlib import Path
from runpy import run_path
from typing import NamedTuple

pipeline = run_path(str(Path(__file__).with_name("pipeline.py")))
T = 3
SECOND = 3000
FRIEND_PERIOD, FRIEND_DEADLINE, FRIEND_BYTES = 50, 24, 160
FEEDBACK_PERIOD, FEEDBACK_BYTES = 500*T, 64
RATE = 1000  # decimal Mbit/s
HOPS = {"T": pipeline["GUARD"], "D": (25,)*10}


class Job(NamedTuple):
    phase: int
    deadline: int
    count: int
    size: int
    kind: str

    @property
    def cost(self):
        return self.count*self.size


class Cut(NamedTuple):
    limit: int
    region: int
    width: int  # 0 denotes the long-run cut
    stage: int
    back: int
    feedback: int
    batches: int
    block: int
    stage_start: int
    feedback_start: int


@lru_cache(None)
def profile(region, incoming):
    return tuple(map(tuple, pipeline["link_profile"](region, incoming)))


def load(region, mode, response, hops=None, feedback=True, stage_bytes=160, incoming=False):
    """Forward data and returning responses keep their relative phase. Feedback is independent."""
    if (mode not in HOPS or type(response) is not int or type(stage_bytes) is not int
            or response < 0 or stage_bytes <= 0):
        raise ValueError("bad mode or packet size")
    hops = HOPS[mode] if hops is None else tuple(hops)
    if (len(hops) != 10 or any(type(h) is not int or h <= 5 for h in hops)
            or sum(hops) > (227 if mode == "T" else 250)):
        raise ValueError("hop budget")
    period = (40 if mode == "T" else 25)*T
    credit = period*(1 if mode == "T" else 2)
    forward, inward = profile(region, incoming), profile(region, not incoming)
    jobs, reports = [], []
    for lane in (0, 1):
        at = 20*T*lane if mode == "T" else 0
        for d, ms in enumerate(hops):
            finish = at + ms*T
            count = forward[lane][d]
            back = inward[lane][d]
            if count:
                jobs.append(Job(at % period, (ms-5)*T, count, stage_bytes, "stage"))
            if response and back:
                if credit <= (ms+5)*T:
                    raise ValueError("no time to acknowledge")
                jobs.append(Job(finish % period, credit-(ms+5)*T, back, response, "back"))
            if feedback and lane == 0:
                if back:
                    reports.append(Job((9-d)*25*T, 20*T, back, FEEDBACK_BYTES, "up"))
                if count:
                    reports.append(Job((10+d)*25*T, 20*T, count, FEEDBACK_BYTES, "down"))
            at = finish
    return period, tuple(jobs), tuple(reports)


def at_width(period, jobs, left, width):
    """Direct reference evaluation for one release phase."""
    totals = defaultdict(int)
    for j in jobs:
        span = width-(j.phase-left)%period-j.deadline
        if span >= 0:
            totals[j.kind] += (1+span//period)*j.cost
    return totals


@lru_cache(256)
def envelope(period, jobs):
    """Maximum work with release and deadline both inside a sliding interval.

    For width >= Dmax, adding a period increases every phase by the same amount.
    """
    max_d = max((j.deadline for j in jobs), default=0)
    total = sum(j.cost for j in jobs)
    best = [(0, 0)]*(period+max_d)
    for left in sorted({j.phase for j in jobs}):
        jumps = [0]*len(best)
        for job in jobs:
            first = (job.phase-left) % period+job.deadline
            for i in range(first, len(best), period):
                jumps[i] += job.cost
        cumulative = 0
        for i, size in enumerate(jumps):
            cumulative += size
            if cumulative > best[i][0]:
                best[i] = cumulative, left

    def query(t):
        if t < 0:
            raise ValueError("negative width")
        rounds = max(0, (t-max_d)//period)
        value, start = best[t-rounds*period]
        return value+rounds*total, start
    return query


def friends(width):
    return max(0, 1+(width-FRIEND_DEADLINE)//FRIEND_PERIOD)


def capacity(region, mode, response, rate=RATE, hops=None, feedback=True, stage_bytes=160, incoming=False):
    """Certified lower and necessary upper number of sporadic friend flows."""
    if type(rate) is not int or rate < 1:
        raise ValueError("expected positive integral Mbit/s")
    period, jobs, reports = load(region, mode, response, hops, feedback, stage_bytes, incoming)
    main, other = envelope(period, jobs), envelope(FEEDBACK_PERIOD, reports)
    all_jobs = jobs+reports
    cycle = lcm(period, FEEDBACK_PERIOD, FRIEND_PERIOD)
    span = max([j.deadline for j in all_jobs]+[FRIEND_DEADLINE])
    blocking = [max([j.size for j in all_jobs if j.deadline > t]
                    + [FRIEND_BYTES if t < FRIEND_DEADLINE else 0]) for t in range(span+1)]
    best = [None, None]
    # Time is integer 1/3 ms. For an integral Mbit/s there are 125*rate/3 bytes per tick.
    def consider(w, work, fb, n, block, x, y):
        room3 = w*125*rate-3*(work+fb)
        for idx, extra in enumerate((block, 0)):
            left = room3-3*extra
            if n == 0:
                if left >= 0:
                    continue
                limit = -1
            else:
                limit = max(-1, left//(3*FRIEND_BYTES*n))
            if best[idx] is None or limit < best[idx].limit:
                if x is None:
                    stage = sum(j.cost for j in jobs if j.kind == "stage")*(cycle//period)
                else:
                    stage = at_width(period, jobs, x, w)["stage"]
                best[idx] = Cut(limit, region, w if x is not None else 0, stage, work-stage,
                                fb, n, extra, x or 0, y or 0)

    for t in range(1, cycle+span):
        work, x = main(t)
        fb, y = other(t)
        n = friends(t)
        if not (work or fb or n):
            continue
        consider(t, work, fb, n, blocking[min(t, span)], x, y)
    consider(cycle, sum(j.cost for j in jobs)*(cycle//period),
             sum(j.cost for j in reports)*(cycle//FEEDBACK_PERIOD),
             cycle//FRIEND_PERIOD, 0, None, None)
    return tuple(best)


def global_limit(mode, response, **kw):
    rows = [(r, weight, *capacity(r, mode, response, **kw)) for r, weight in pipeline["equivalent_regions"]()]
    return min(x[2] for x in rows), min(x[3] for x in rows), rows



# The remainder is for 1 Gbit/s. Offset arithmetic uses 375000 units/ms, so all
# open interval endpoints below are integers even for a 6-byte response.
UNIT = 125000
PER_MS = T*UNIT


@lru_cache(2048)
def segments(period, jobs, t):
    """All relevant periodic groups fitting in t ticks, anchored at a release."""
    blocks = set()
    for left in {j.phase for j in jobs}:
        endpoints = defaultdict(int)
        for job in jobs:
            earliest = (job.phase-left) % period + job.deadline
            for width in range(earliest, t+1, period):
                endpoints[width] += job.cost
        running = 0
        for width, extra in sorted(endpoints.items()):
            running += extra
            blocks.add((running, left, width))
    return sorted(blocks, reverse=True)


def subtract_open(ranges, a, b, circle):
    """Closed allowed offsets minus (a,b) and all its translates by circle."""
    if b <= a:
        return ranges
    length = b-a
    if length > circle:
        return []
    start = a % circle
    for x in (start-circle, start):
        y = x + length
        out = []
        for lo, hi in ranges:
            if hi <= x or lo >= y:
                out.append((lo, hi))
            else:
                if lo <= x:
                    out.append((lo, x))
                if hi >= y:
                    out.append((y, hi))
        ranges = out
    return ranges


def allowed(mode, response, k, blocking=True, hops=None, regions=None, guard_us=0, incoming=False):
    """All common feedback offsets, modulo 20 or 25 ms, against arbitrary friend phase."""
    from math import gcd
    if type(k) is not int or k < 0 or type(guard_us) is not int or not 0 <= guard_us < 8000:
        raise ValueError("invalid friends or launch reserve")
    # Gate all jobs at nominal release + guard. Absolute deadlines do not change.
    # In a worst nominal interval of length w the service then has w - guard.
    penalty = 125*guard_us
    regions = regions if regions is not None else [r for r, _ in pipeline["equivalent_regions"]()]
    ranges = None
    for region in regions:
        p, s, f = load(region, mode, response, hops, incoming=incoming)
        q = FEEDBACK_PERIOD
        span = max(j.deadline for j in s+f)
        circle = gcd(p, q)*UNIT
        if ranges is None:
            ranges = [(0, circle)]
        main, other = envelope(p, s), envelope(q, f)
        cycle = lcm(p, q, FRIEND_PERIOD)
        if T*(sum(j.cost for j in s)*(cycle//p) + sum(j.cost for j in f)*(cycle//q)
              + k*FRIEND_BYTES*(cycle//FRIEND_PERIOD)) > cycle*UNIT:
            return []
        # The set of job groups that can fit separately, the blocking bound and
        # the sporadic packet count are constant over [t,t+1). Relative phase
        # remains continuous. Remove all offsets that allow joint overload.
        for t in range(1, cycle+span):
            stage, report = main(t)[0], other(t)[0]
            count = friends(t)
            if not (stage or report or count):
                continue
            extra = k*count*FRIEND_BYTES+penalty
            if blocking and t < span:
                extra += max([j.size for j in s+f if j.deadline > t] +
                             [FRIEND_BYTES if k and t < FRIEND_DEADLINE else 0])
            budget = t*UNIT-T*extra
            if T*(stage+report) <= budget:
                continue
            if T*max(stage, report) > budget:
                return []
            for a, u, x in segments(p, s, t):
                if T*(a+report) <= budget:
                    break
                for b, v, y in segments(q, f, t):
                    if T*(a+b) <= budget:
                        break
                    limit = min(T*(a+b+extra), (t+1)*UNIT)
                    left = (u-v+x)*UNIT-limit
                    right = (u-v-y)*UNIT+limit
                    ranges = subtract_open(ranges, left, right, circle)
                    if not ranges:
                        return []
    return ranges


def optimize(mode, response, blocking=True, hops=None, guard_us=0, fixed_ms=None, incoming=False):
    """Integer optimum for one offset shared by all regions for the chosen test."""
    lo = -1
    hi = 6251
    winner = []
    while hi > lo+1:
        k = (lo+hi)//2
        feasible = allowed(mode, response, k, blocking, hops, guard_us=guard_us, incoming=incoming)
        if fixed_ms is not None:
            chosen = (fixed_ms % (20 if mode == "T" else 25))*PER_MS
            feasible = [(a, b) for a, b in feasible if a <= chosen <= b]
        if feasible:
            lo, winner = k, feasible
        else:
            hi = k
    return lo, winner


def ms_ranges(ranges):
    return [(float(F(x, PER_MS)), float(F(y, PER_MS))) for x, y in ranges]


if __name__ == "__main__":
    for incoming in (False, True):
        print("ingress" if incoming else "egress")
        for mode in HOPS:
            for response, use_feedback in ((0, False), (0, True), (6, True), (64, True)):
                lo, hi, _ = global_limit(mode, response, feedback=use_feedback, incoming=incoming)
                print(mode, response, use_feedback, lo, hi)
            for response in (6, 64):
                for guard in (0, 1000):
                    k, intervals = optimize(mode, response, guard_us=guard, incoming=incoming)
                    print("offset", mode, response, guard, k, ms_ranges(intervals),
                          "next without blocking", ms_ranges(allowed(mode, response, k+1, False,
                                                                     guard_us=guard, incoming=incoming)))
