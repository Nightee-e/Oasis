"""Inductive certificate for repeated 4 s handoffs. No network I/O."""
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import relay_guard as g
import relay_frontier as f
from reserved_gate import Calendar, Gate
from stage_envelope import NS, BURST, ceildiv

CYCLE = g.N * g.STEP


def sustained_floor(fixed, q):
    """Even the fault-free history owes one copy per generation forever."""
    size = g.N*q + sum(n for _, n in fixed)
    max_period = CYCLE // size
    g.require(max_period > 0, "unrepresentable service period")
    return ceildiv(NS, max_period)


def cold_prefix(fixed, q, rate, rounds):
    """First rejected generation with no replication, including the final tail.

    Use the original cold-start reservations, not a wrapped extra charge.
    This relaxes all failure requirements and permits the last stage to spill.
    """
    g.require(rounds >= 1 and rate > 0, "invalid prefix")
    calendar = Calendar.build(((t+i*CYCLE, n) for i in range(rounds) for t, n in fixed),
                              ceildiv(NS, rate), BURST)
    gate = Gate(calendar)
    for j in range(rounds*g.N):
        if gate.place(j*g.STEP, j*g.STEP+g.SPARE, q) is None:
            return j
    return None


def carry(calendar, q, tickets, debt):
    """Charge all reservations, including muted copies and every trailing pose."""
    finish = debt
    for at, n in sorted(list(calendar.fixed) + [(t.at, q) for t in tickets]):
        g.require(0 <= at < CYCLE, "charge outside epoch")
        finish = max(finish, at) + n*calendar.period
        g.require(finish <= at + calendar.burst*calendar.period, "bucket overflow")
    return max(0, finish-CYCLE)


def plans(calendar, q, loss, debt):
    mode, repair = f.POLICIES[loss]
    normal = None
    for fault in g.faults():
        tickets = g.schedule(calendar, q, mode, 4, fault, repair, initial_debt=debt)
        g.require(tickets is not None, "deadline miss")
        if fault is None:
            normal = tickets
        else:
            notice = (fault[0]+4)*g.STEP
            g.require([t for t in tickets if t.at < notice] ==
                      [t for t in normal if t.at < notice], "advance fault knowledge")
        missing, peak = g.reception(tickets, fault)
        g.require(len(missing) <= (loss if fault else 0), "loss target")
        g.require(tickets[-1].at + g.FLIGHT < CYCLE, "unfinished flight")
        # Previous epoch's final delivered generation was generated at -STEP.
        peak = max(peak, g.STEP+tickets[0].at+g.FLIGHT)
        yield tickets, carry(calendar, q, tickets, debt), len(missing), peak


def certify(fixed, q, loss, rate):
    wrapped = sorted((t % CYCLE, n) for t, n in fixed)
    calendar = Calendar.build(wrapped, ceildiv(NS, rate), BURST)
    # The cold pass proposes a bound. Only the second pass proves closure.
    debt = max(d for _, d, _, _ in plans(calendar, q, loss, 0))
    branches = list(plans(calendar, q, loss, debt))
    end = max(d for _, d, _, _ in branches)
    g.require(end <= debt, "no inductive certificate at proposed debt")
    return dict(target=loss, min_Bps=rate, min_KiBps=ceildiv(rate, 1024),
                period_ns=calendar.period, initial_debt_ns=debt, end_debt_max_ns=end,
                branches=len(branches), worst_lost=max(b[2] for b in branches),
                peak_age_ns=max(b[3] for b in branches),
                headroom_ns=min(t.slack for ts, *_ in branches for t in ts))


def solve():
    fixed, q = g.assumptions()
    average = sustained_floor(fixed, q)
    for loss in (2, 1, 0):
        finite = f.lower(fixed, q, f.necessary(loss))
        yield dict(finite_Bps=finite, sustained_floor_Bps=average,
                   **certify(fixed, q, loss, max(average, finite)))


if __name__ == "__main__":
    rows = list(solve())
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
