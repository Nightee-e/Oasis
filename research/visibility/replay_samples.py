"""Rebuild whole-matching calendars for D independently from the phase search."""
from heapq import heappop, heappush
from pathlib import Path
from collections import Counter
import json

MS = 3_000_000  # integer thirds of a nanosecond
CYCLE = 500*MS
UNIT = 24       # per byte


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def workload(reply, delay, q):
    """Each charge is a matching of simultaneously usable cross-region edges."""
    check(reply in (6,64) and delay in (0,1), "configuration")
    check(len(q) in (50,100) and all(type(v) is int and v >= 0 for v in q), "phase counts")
    rows = []
    def add(at,span,size,count,kind):
        if count:
            # Origin is the first ready time, not the nominal sampling time.
            # Shift both timestamps so no future release leaks into the carry queue.
            rows.append((at, at+(span-delay)*MS, size,count,kind))
    for t in range(0,CYCLE,25*MS):
        # 10 head + 5,550 tail on the heavier lane. 10 + 4,440 on the other.
        # The tail lanes exchange roles in odd groups. Matchings are aligned
        # by rank in each group's concatenation, not by the lane name.
        add(t,20,160,10010,"stage")
        add(t,20,reply,10010,"reply")
    for i in range(20):
        depth = 10-i if i<10 else i-9
        count = 10 if depth <= 7 else 5*10**(depth-7)
        add((14+25*i)*MS,20,64,count,"feedback")
    tick = (50*MS//3)//len(q)
    for j in range(30):
        for phase,count in enumerate(q):
            add((j*len(q)+phase)*tick,8,160,count,"friend")
    return sorted(rows)


def replay(reply, delay, q):
    rows = workload(reply,delay,q)
    expected = Counter()
    for _,_,_,count,kind in rows:
        expected[kind] += count
    check(expected["friend"] == 30*sum(q), "sample balance")
    # Allow a packet to straddle a cycle boundary. It has already been charged.
    pending, clock, previous = [], 0, (0,())
    for lap in range(5):
        counts = Counter()
        slack = {}
        i = 0
        while clock < CYCLE:
            if not pending:
                if i == len(rows):
                    clock = CYCLE
                    break
                clock = max(clock,rows[i][0])
            while i < len(rows) and rows[i][0] <= clock:
                _,deadline,size,count,kind = rows[i]
                heappush(pending,(deadline,i,count,size,kind))
                i += 1
            deadline,idx,count,size,kind = heappop(pending)
            ready = deadline - (rows[idx][1] - rows[idx][0])
            check(clock >= ready, ("early", lap, idx, kind, clock, ready))
            clock += size*UNIT
            check(clock <= deadline, ("late",lap,idx,kind,clock-deadline))
            slack[kind] = min(slack.get(kind,CYCLE),deadline-clock)
            counts[kind] += 1
            if count > 1:
                heappush(pending,(deadline,idx,count-1,size,kind))
        # The last packet can pass over one or more releases.
        for idx in range(i,len(rows)):
            _,deadline,size,count,kind = rows[idx]
            heappush(pending,(deadline,idx,count,size,kind))
        state = (clock-CYCLE,tuple(sorted((d-CYCLE,i,n,b,k) for d,i,n,b,k in pending)))
        if state == previous:
            check(counts == expected, "dropped or repeated packet")
            return lap+1,dict(counts),slack
        previous = state
        clock,pending = state[0],list(state[1])
    raise ValueError("boundary state did not repeat")


def read():
    rows = [json.loads(x) for x in Path(__file__).with_name("dual-phases.jsonl").read_text().splitlines()]
    check([(r["reply"],r["delay"]) for r in rows] == [(64,0),(64,1),(6,0),(6,1)],"missing cases")
    return rows


if __name__ == "__main__":
    for r in read():
        print(r["reply"],r["delay"],sum(r["q"]),replay(**r))
