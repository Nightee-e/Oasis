"""Exact integer checks of the supplied calendar. Standard library, no optimizer."""
from heapq import heappop, heappush
from itertools import product
from pathlib import Path
from runpy import run_path
import json

model = run_path(str(Path(__file__).with_name("port_calendar.py")))
CAP, PACKET = 125000, 160
shared = run_path(str(Path(__file__).with_name("shared_egress.py")))


def check(ok, message):
    if not ok:
        raise ValueError(message)


def replay(slots, head, jobs):
    """Place entire tail matchings by earliest deadline. Stop at a repeating state."""
    n = len(slots)
    pending, previous = [], ()
    events = [[] for _ in slots]
    for index, job in enumerate(jobs):
        events[job.release].append((index, job))
    for turn in range(6):
        count = 0
        for t, quota in enumerate(slots):
            room = CAP - quota*PACKET - head[t]
            check(room >= 0, "head overflow")
            for index, job in events[t]:
                heappush(pending, (job.deadline, index, job.count, job.size))
            while pending:
                due, index, left, size = heappop(pending)
                take = min(left, room//size)
                room -= take*size
                count += take
                if take < left:
                    heappush(pending,(due,index,left-take,size))
                    break
            check(not pending or pending[0][0] > t+1, "tail overdue")
        state = tuple(sorted((d-n,i,k,b) for d,i,k,b in pending))
        if state == previous:
            check(count == sum(j.count for j in jobs), "cycle loss")
            return turn+1, count
        pending, previous = list(state), state
    raise ValueError("did not reproduce boundary state")


def worst_gap(slots, k):
    """Worst wait from just missing a start to completion of the next same colour.

    Count bytes on a 1 Gbit/s port. The opportunity pattern repeats every n ms,
    while the colour counter advances continuously across the boundary.
    """
    starts = [t*CAP+j*PACKET for t,q in enumerate(slots) for j in range(q)]
    check(0 < k <= len(starts), "no colour service")
    n = len(slots)
    following = starts[k:]+[n*CAP+x for x in starts[:k]]
    return max(b-a+PACKET for a,b in zip(starts,following))


def audit_head(mode, reply, delay, expected):
    length, jobs = model["batches"](mode,reply,delay,0)
    groups = model["head_groups"](mode,jobs)
    actual, used = [0]*length, []
    for (t,lane,kind), members in groups.items():
        check(len({j.hop for j in members}) == len(members), "repeated hop")
        for j in members:
            check(j.count == 10 and j.size == members[0].size, "head matching")
            check(j.lane == lane and j.kind == kind and j.hop <= 7, "mixed head")
            check((t-j.release)%length < j.deadline-j.release, "head timing")
            used.append(j)
        actual[t] += members[0].size*10
    check(sorted(used) == [j for j in jobs if j.hop <= 7], "missing head")
    check(actual == expected, "head accounting")


def verify(row):
    mode, reply, delay = row["mode"], row["reply"], row["delay"]
    slots, k = row["slots"], row["k"]
    head, tails = model["parts"](mode,reply,delay)
    audit_head(mode,reply,delay,head)
    check(len(slots) == len(head), "calendar length")
    check(type(k) is int and k > 0, "invalid colour count")
    check(all(type(q) is int and 0 <= q <= CAP//PACKET for q in slots), "bad quota")
    width = 8-delay
    twice = slots*2
    rolling = min(sum(twice[i:i+width]) for i in range(len(slots)))
    check(rolling >= k+1, "rolling minimum")
    gap = worst_gap(slots,k)
    check(gap <= width*CAP, "late friend")
    cycles = [replay(slots, head, jobs) for jobs in tails]
    return rolling, gap*8, cycles


def upper(row):
    """Necessary for any fixed reservation. Witnesses on one actual port of region 2."""
    e = shared
    mode, fee, delay = row["mode"], row["reply"], row["delay"]
    # Each witness: direction at region 2, start (including delay), end.
    windows = {("T",6,0):(False,478,542), ("T",6,1):(False,479,542),
               ("T",64,0):(True,482,562), ("T",64,1):(False,479,542),
               ("D",6,0):(False,475,547), ("D",6,1):(False,1,45),
               ("D",64,0):(False,0,20), ("D",64,1):(False,1,20)}
    incoming, start, end = windows[mode,fee,delay]
    p, main, feedback = e["load"](2, mode, fee, incoming=incoming)
    def due(jobs, period, shift):
        return sum(e["at_width"](period, jobs, 3*(start-delay-shift),
                                 3*(end-start+delay)).values())
    fixed = due(main,p,0) + due(feedback,1500,14)
    times = (end-start)//(8-delay)
    return ((end-start)*CAP-fixed)//(times*PACKET), fixed, times


def read():
    path = Path(__file__).with_name("port-slots.jsonl")
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    settings = [(r["mode"],r["reply"],r["delay"]) for r in rows]
    check(settings == list(product(("T","D"),(6,64),(0,1))), "missing settings")
    return rows


if __name__ == "__main__":
    for r in read():
        print(r["mode"],r["reply"],r["delay"],r["k"],verify(r),"upper",upper(r),flush=True)
