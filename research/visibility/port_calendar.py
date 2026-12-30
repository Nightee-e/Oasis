"""A periodic two-port calendar for the fixed dual layout, all times in ms.

Each millisecond starts with reserved friend opportunities. The head and
tails then send matchings (not individual flows) on the remaining fabric.
"""
from collections import defaultdict
from itertools import combinations
from typing import NamedTuple

CAP = 125000   # bytes per port per millisecond, 1 Gbit/s
PACKET = 160
OFFSET = 14
GUARD = (20, 24, 25, 23, 22, 23, 21, 22, 22, 25)


class Batch(NamedTuple):
    release: int
    deadline: int
    hop: int
    lane: int
    kind: str
    count: int
    size: int

    @property
    def work(self):
        return self.count*self.size


def batches(mode, reply, delay, parity):
    """One period with releases reduced modulo the period, retaining true deadlines."""
    if mode not in ("T","D") or reply not in (6,64) or delay not in (0,1) or parity not in (0,1):
        raise ValueError("unknown setting")
    length = 1000 if mode == "T" else 500
    cadence = 40 if mode == "T" else 25
    credit = 40 if mode == "T" else 50
    hops = GUARD if mode == "T" else (25,)*10
    jobs = []
    for lane in (0,1):
        start = 20*lane if mode == "T" else 0
        for h, budget in enumerate(hops, 1):
            if h <= 7:
                degree = 10
            else:
                degree = (5-(parity ^ lane))*10**(h-7)
            def add(kind, size, when, end, repeat):
                for t in range((when+delay) % repeat, length, repeat):
                    jobs.append(Batch(t, t+end-when-delay, h, lane, kind, degree, size))
            add("stage", PACKET, start, start+budget-5, cadence)
            add("reply", reply, start+budget, start+credit-5, cadence)
            if lane == 0:
                for kind, layer in (("up",10-h), ("down",9+h)):
                    when = OFFSET+25*layer
                    add(kind, 64, when, when+20, 500)
            start += budget
    return length, sorted(jobs)


def head_groups(mode, jobs):
    """Pick simultaneous whole milliseconds for same-lane, same-kind head edges.

    Each recurring release maps to the first chosen point in its own window.
    The return value retains the precise member batches for verification.
    """
    length, cadence = (1000,40) if mode == "T" else (500,25)
    groups = defaultdict(list)
    periodic = defaultdict(list)
    for job in jobs:
        if job.hop > 7:
            continue
        if job.kind in ("up","down"):
            groups[job.release, job.lane, job.kind].append(job)
        else:
            periodic[job.lane, job.kind].append(job)
    for (lane, kind), records in periodic.items():
        windows = {tuple(t%cadence for t in range(j.release,j.deadline))
                   for j in records}
        points = sorted({w[0] for w in windows})
        chosen = next(s for k in range(1,len(points)+1) for s in combinations(points,k)
                      if all(any(t in w for t in s) for w in windows))
        for j in records:
            t = next(t for t in range(j.release,j.deadline) if t%cadence in chosen)
            groups[t%length,lane,kind].append(j)
    return groups


def parts(mode, reply, delay):
    length, even = batches(mode,reply,delay,0)
    _, odd = batches(mode,reply,delay,1)
    head = [0]*length
    for (t,_,_), members in head_groups(mode,even).items():
        head[t] += members[0].work
    tails = [[j for j in batch if j.hop >= 8] for batch in (even, odd)]
    return head, tails


def jobs_in_windows(length, jobs):
    """Required workload in [start,end) at all release/deadline breakpoints."""
    span = max(j.deadline-j.release for j in jobs)
    for start in sorted({j.release for j in jobs}):
        due = defaultdict(int)
        for job in jobs:
            first = job.deadline + (length if job.release < start else 0)
            for end in range(first, start+length+span+1, length):
                due[end] += job.work
        demand = 0
        for end, size in sorted(due.items()):
            demand += size
            yield start, end, demand
