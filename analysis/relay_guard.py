"""Blind relay failure during an admitted handoff. Offline unicast simulation."""
import csv
import json
from pathlib import Path
import sys
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from reserved_gate import Calendar, Gate
from stage_burst import observations, poses, share
from stage_envelope import NS, BURST, ceildiv
from stage_reserve import require

MS = 10**6
STEP, DEADLINE, FLIGHT = 25*MS, 50*MS, 10*MS
SPARE = DEADLINE-FLIGHT
N, FIRST, LAST = 160, 80, 95
MODES = {"single": ("A",), "rotate": ("A", "B"), "third": ("A", "AB", "B"),
         "both": ("AB",)}


def assumptions():
    price = observations("all-kib")["pose"]
    slots = poses()
    fixed = [(s*NS+t, share(price, 35, i)) for s in range(4) for i, t in enumerate(slots)]
    raw = (HERE/"source-handoff-windows.jsonl").read_text(encoding="utf-8-sig")
    clean = [r for r in map(json.loads, raw.splitlines()) if r["fault"] == "None"]
    require(len(clean) == 16, "new calibration")
    # Combined, amortized quote. Never use as a bound on actual UDP packets.
    q = max(ceildiv(sum(r["wire"][0]["sent_B"])-4*price, N if r["via"] else N+16)
            for r in clean)
    require((price, q) == (24576, 360), "calibration changed")
    return fixed, q


class Job(NamedTuple):
    generation: int
    relay: str
    release: int
    repair: bool = False


class Ticket(NamedTuple):
    job: Job
    at: int
    slack: int
    sent: bool


def actions(mode, lag, outage=None, repair=True):
    """lag in whole generations. The notice precedes dispatch at the same instant."""
    require(mode in MODES and lag in (0, 1, 4), "mode or lag")
    if outage is not None:
        f, bad = outage
        require(FIRST <= f <= LAST and bad in ("A", "B"), "fault")
    else:
        f, bad = N, None
    notice = f+lag
    survivor = "B" if bad == "A" else "A"
    pattern = MODES[mode]
    previous = ""
    for g in range(N):
        if g == notice and lag and previous == bad and repair:
            # Only the immediately preceding unprotected generation is still timely.
            yield Job(g-1, survivor, g*STEP, True)
        if g >= notice:
            targets = survivor
        elif g < FIRST:
            targets = "A"
        elif lag == 4 and mode in ("third", "both") and g == LAST+3:
            # Hold generation 98 for one tick. At 99 every possible notice has arrived.
            # No blind transmission, hence no repair for this job.
            previous = ""
            yield Job(g, survivor if notice <= g+1 else "B", (g+1)*STEP)
            continue
        elif g > LAST+max(0, lag-1):
            targets = "B"
        else:
            targets = pattern[(g-FIRST) % len(pattern)]
        for relay in targets:
            yield Job(g, relay, g*STEP)
        previous = targets


def schedule(calendar, q, mode, lag, outage=None, repair=True, *, initial_debt=0):
    gate = Gate(calendar, initial_debt=initial_debt)
    tickets = []
    for job in actions(mode, lag, outage, repair):
        if job.repair and tickets[-1].at >= job.release:
            # The outstanding single reservation will be redirected in place.
            continue
        due = job.generation*STEP+SPARE
        at = gate.place(job.release, due, q)
        if at is None:
            return None
        # Inspect the notice again at dispatch. A single unsent copy changes
        # destination in place. For a pair keep just the survivor, leaving
        # the unused debit reserved. Never reclaim it to make other jobs fit.
        mute = (outage is not None and job.relay == outage[1]
                and at >= (outage[0]+lag)*STEP)
        if mute and len(MODES[mode][(job.generation-FIRST) % len(MODES[mode])]) == 1:
            job = job._replace(relay="B" if job.relay == "A" else "A")
            mute = False
        tickets.append(Ticket(job, at, due-at, not mute))
    return tickets


def reception(tickets, outage):
    arrivals = {}
    for job, at, _, sent in tickets:
        if not sent:
            continue
        g = job.generation
        t = at+FLIGHT
        # A physical cut can also lose an earlier generation still in flight.
        if outage and job.relay == outage[1] and t >= outage[0]*STEP:
            continue
        require(t <= g*STEP+DEADLINE, "expired")
        arrivals[g] = min(arrivals.get(g, t), t)
    require(0 in arrivals and N-1 in arrivals, "endpoints")
    # Latest generation wins. Late older frames do not refresh the display.
    latest, peak = -1, 0
    for t, g in sorted((t, g) for g, t in arrivals.items()):
        if g > latest:
            if latest >= 0:
                peak = max(peak, t-latest*STEP)
            latest = g
    return tuple(g for g in range(N) if g not in arrivals), peak


def faults():
    return [None]+[(g, path) for g in range(FIRST, LAST+1) for path in "AB"]


def evaluate(fixed, q, k, mode, lag, repair=True):
    calendar = Calendar.build(fixed, ceildiv(NS, 1024*k), BURST)
    rows = []
    for fault in faults():
        tickets = schedule(calendar, q, mode, lag, fault, repair)
        if tickets is None:
            return None
        missing, peak = reception(tickets, fault)
        rows.append((len(missing), peak, len(tickets), min(t.slack for t in tickets)))
    lost, peak, count, slack = zip(*rows)
    require(lost[0] == 0, "loss without failure")
    return dict(B=q, kib=k, lag_ms=lag*25, pattern=mode, repair=int(repair),
                lost_max=max(lost), peak_age_ns=max(peak), booked_max=max(count),
                headroom_ns=min(slack))


def report():
    fixed, q = assumptions()
    for lag in (0, 1, 4):
        for repair in (False, True):
            for mode in (("single", "rotate") if lag < 4 else MODES):
                for k in (38, 39, 40, 41, 42, 48, 49):
                    r = evaluate(fixed, q, k, mode, lag, repair)
                    if r is not None:
                        yield r


if __name__ == "__main__":
    rows = list(report())
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
