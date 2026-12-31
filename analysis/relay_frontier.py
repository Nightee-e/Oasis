"""Lower certificates and matching causal policies for the 100 ms notice case."""
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from relay_guard import (assumptions, faults, schedule, reception, FIRST, LAST, N,
                         SPARE, STEP, NS, BURST, ceildiv, require)
from reserved_gate import Calendar, Gate

LENGTH = LAST-FIRST+3
POLICIES = {2: ("rotate", False), 1: ("third", True), 0: ("both", False)}


def minimal_covers():
    """All inclusion-minimal sets meeting every length-3 subinterval."""
    blocks = [7 << start for start in range(LENGTH-2)]
    masks = {0}
    for w in blocks:
        new = set()
        for mask in masks:
            if mask & w:
                new.add(mask)
            else:
                for i in (1, 2, 4):
                    new.add(mask | (w*i//7))
        # A strict superset can always be reconstructed by later choices.
        masks = {m for m in new if not any((m ^ (1 << i)) in new
                                             for i in range(LENGTH) if m & (1 << i))}
    for m in sorted(masks):
        if all(any(w & m == 1 << i for w in blocks)
               for i in range(LENGTH) if m & (1 << i)):
            yield tuple(FIRST+i for i in range(LENGTH) if m & (1 << i))


def necessary(loss):
    if loss == 2:
        return [()]
    if loss == 1:
        return list(minimal_covers())
    if loss == 0:
        return [tuple(range(FIRST, FIRST+LENGTH))]
    raise ValueError("unknown target")


def baseline(calendar, q, extras):
    """Ignore all actual faults, give all packets their entire legal windows."""
    gate = Gate(calendar)
    for g in range(N):
        for _ in range(1 + int(g in extras)):
            if gate.place(g*STEP, g*STEP+SPARE, q) is None:
                return False
    return True


def possible(fixed, q, sets, rate):
    try:
        cal = Calendar.build(fixed, ceildiv(NS, rate), BURST)
    except ValueError:
        return False
    return any(baseline(cal, q, s) for s in sets)


def lower(fixed, q, sets):
    lo, hi = 0, NS
    require(possible(fixed, q, sets, hi), "no rate")
    while hi-lo > 1:
        mid = (lo+hi)//2
        if possible(fixed, q, sets, mid):
            hi = mid
        else:
            lo = mid
    return hi


def witness(fixed, q, loss, rate):
    mode, repair = POLICIES[loss]
    cal = Calendar.build(fixed, ceildiv(NS, rate), BURST)
    worst, peak, margin, booked = 0, 0, NS, 0
    for fault in faults():
        tickets = schedule(cal, q, mode, 4, fault, repair)
        require(tickets is not None, "lower bound is not attained")
        missing, age = reception(tickets, fault)
        require(fault is not None or not missing, "no-fault loss")
        worst, peak = max(worst, len(missing)), max(peak, age)
        margin = min(margin, *(t.slack for t in tickets))
        booked = max(booked, len(tickets))
    require(worst <= loss, "counterexample")
    return dict(target=loss, min_Bps=rate, min_KiBps=ceildiv(rate, 1024),
                pattern=mode, repair=int(repair), cases=len(faults()),
                worst_lost=worst, peak_age_ns=peak, headroom_ns=margin,
                max_booked=booked)


def solve():
    fixed, q = assumptions()
    for loss in (2, 1, 0):
        sets = necessary(loss)
        result = witness(fixed, q, loss, lower(fixed, q, sets))
        yield dict(minimal_sets=len(sets), **result)


if __name__ == "__main__":
    rows = list(solve())
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
