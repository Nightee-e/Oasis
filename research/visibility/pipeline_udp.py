"""Ten-hop loopback with real fan-out and responses. Standard library only, Python >=3.9."""
import argparse
from collections import Counter, defaultdict, deque
from contextlib import ExitStack
from heapq import heappush, heappop
import json
from pathlib import Path
from random import Random
from runpy import run_path
from selectors import DefaultSelector, EVENT_READ
import socket
import struct
import time

spec = run_path(str(Path(__file__).with_name("pipeline.py")))
layout, dispatch = spec["Layout"]("dual"), spec["dispatch"]
VIEWER = 9_999_999_999
MS, STEP, LIMIT = 1_000_000, 25_000_000, 250_000_000
WARM, COUNT = 8, 80
LOOP = "127.0.0.1"
CLOCK = time.perf_counter_ns
HEADER = struct.Struct("!iBB")
MODES = ("legacy", "paced", "dual")
PATH = [layout.path(VIEWER, i) for i in (0, 1)]
CHILDREN = {(t, d): layout.children(PATH[t][d], t) for t in (0, 1) for d in range(10)}
NODES = sorted({0} | {v for children in CHILDREN.values() for v in children})


def require(value, reason):
    if not value:
        raise ValueError(reason)


def cases():
    base = [(busy, stop, mode) for busy in (0, 35) for stop in (-1, 0, 1) for mode in MODES]
    return [(swap, *p) for swap in (0, 1) for p in (base if not swap else reversed(base))]


def stopped(g, lane, depth, stop):
    return lane == stop and depth == 5 and 24 <= g < 40


def window_cases():
    return [(swap, 35, stop, "dual", slots)
            for swap, order in ((0, (-1, 0, 1)), (1, (1, 0, -1)))
            for i, stop in enumerate(order)
            for slots in ((1, 2) if (i+swap)%2 == 0 else (2, 1))]


class Receiver:
    """Causal writes. Sees only validated reads, generation clocks and local time."""
    def __init__(self, origin, reserve=0):
        self.reserve = reserve
        self.origin = origin
        self.pending = {}
        self.g = 0
        self.previous = False
        self.writes = [None]*COUNT
        self.state = None

    def receive(self, g, at, body):
        if self.g <= g < COUNT and at <= self.origin + g*STEP + LIMIT:
            self.pending.setdefault(g, body)

    def poll(self):
        while self.g < COUNT:
            g = self.g
            due = self.origin+g*STEP
            target = due + spec["playout"](g, 0, self.previous, LIMIT-self.reserve*MS, MS)
            now = CLOCK()
            if now < target:
                return target
            if g not in self.pending:
                if now <= due+LIMIT:
                    return due+LIMIT+1
                self.previous = False
            else:
                self.state = g, self.pending.pop(g)
                self.writes[g] = CLOCK()-due
                self.previous = True
            self.g += 1
        return None


def play_cases():
    return [(*case, 1, True) for case in cases() if case[-1] == "paced"]


def guard_cases():
    return [(*p, margin) for i, p in enumerate(play_cases()) for margin in ((0, 3) if i%2 == 0 else (3, 0))]


def write_metrics(record):
    trace, writes = record["arrivals"], record["writes"]
    require(len(trace) == len(writes) == COUNT, "short playback")
    previous = False
    times, delays, ages = [], [], []
    for g, (p, write) in enumerate(zip(trace, writes)):
        first = min((v for v in p if v is not None), default=None)
        target = spec["playout"](g, first, previous, LIMIT, MS, record.get("reserve", 0)*MS)
        previous = target is not None
        if target is None:
            require(write is None, "phantom write")
        else:
            require(write is not None and write >= target, "missing or premature write")
            times.append(g*STEP+write)
            delays.append(write-target)
            ages.append(write)
    gaps = [b-a for a, b in zip(times, times[1:])]
    require(all(t >= 0 for t in gaps), "write ordering")
    return dict(writes=len(times), gaps=len(gaps), over40=sum(x>40*MS for x in gaps),
                over4frames=sum(x*90>4000*MS for x in gaps),
                max_gap_ms=max(gaps)/MS if gaps else None,
                max_late_ms=max(delays)/MS if delays else None,
                over250=sum(x>LIMIT for x in ages),
                max_age_ms=max(ages)/MS if ages else None)


def run(swap, busy, stop, mode, slots=1, play=False, reserve=0):
    with ExitStack() as stack:
        sel = stack.enter_context(DefaultSelector())
        socks, addr = {}, {}
        for v in NODES:
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            sock.bind((LOOP, 0))
            sock.setblocking(False)
            sel.register(sock, EVENT_READ, v)
            socks[v], addr[v] = sock, sock.getsockname()
        return measure(sel, socks, addr, swap, busy, stop, mode, slots, play, reserve)


def measure(sel, socks, addr, swap, busy, stop, mode, slots, play, reserve):
    # Each directed edge has a FIFO and a bounded set of credits. Teardown never grants a credit.
    require(slots in (1, 2), "unsupported window")
    queues, current = defaultdict(deque), {}
    free = defaultdict(lambda: [0]*slots)
    peak = [0, 0]
    signals, data = [], {}
    reverse = {a: i for i, a in addr.items()}
    events, trace, totals = [], {}, [Counter(), Counter()]
    random = Random(100)
    start = CLOCK()+(WARM+1)*STEP
    finish = start+(COUNT-1)*STEP+LIMIT+100*MS
    viewer = Receiver(start, reserve) if play else None
    for g in range(-WARM, COUNT):
        heappush(events, (start+g*STEP, 0, g, 0))
        for lane, offset in dispatch(mode, g, swap):
            heappush(events, (start+g*STEP+offset*MS, 1, g, lane))
            trace[g, lane] = [[None]*3 for _ in range(10)]

    def bump(g, lane, field):
        if g >= 0:
            totals[lane][field] += 1

    def push(edge):
        if not queues[edge]:
            return
        t, depth, v = edge
        eligible = [(at, i) for i, at in enumerate(free[edge]) if at is not None]
        if not eligible:
            return
        when, slot = min(eligible)
        while queues[edge]:
            g, body = queues[edge][0]
            due = start+g*STEP
            at = CLOCK()
            if at > due+LIMIT:
                queues[edge].popleft()
                bump(g, t, "expired")
                continue
            if at < when:
                heappush(signals, (min(when, due+LIMIT+1), edge))
                return
            queues[edge].popleft()
            src = PATH[t][depth]
            packet = HEADER.pack(g, t, depth) + body
            stamp = CLOCK()
            if stamp > due+LIMIT:
                bump(g, t, "expired")
                continue
            require(socks[src].sendto(packet, addr[v]) == 160, "data length")
            if g >= 0:
                in_use = sum(tm is None or tm > stamp for tm in free[edge])
                peak[t] = max(peak[t], in_use+1)
            current[edge, g] = (slot, stamp)
            free[edge][slot] = None
            if v == PATH[t][depth+1]:
                trace[g, t][depth][0] = stamp-due
            bump(g, t, "sent")
            return

    def offer(g, t, depth, body):
        if stopped(g, t, depth, stop):
            bump(g, t, "stopped")
            return
        for v in CHILDREN[t, depth]:
            edge = (t, depth, v)
            queues[edge].append((g, body))
            push(edge)

    while True:
        next_write = viewer.poll() if play else None
        now = CLOCK()
        if now >= finish:
            break
        wake = min(events[0][0] if events else finish, signals[0][0] if signals else finish)
        if next_write is not None:
            wake = min(wake, next_write)
        if events and events[0][0] == wake and wake <= now:
            _, kind, g, t = heappop(events)
            if not kind:
                data[g] = random.randbytes(160-HEADER.size)
            else:
                offer(g, t, 0, data[g])
            continue
        if signals and signals[0][0] == wake and wake <= now:
            _, edge = heappop(signals)
            push(edge)
            continue
        for key, _ in sel.select(max(0, wake-now)/1e9):
            sock, v = key.fileobj, key.data
            try:
                packet, source = sock.recvfrom(161)
            except BlockingIOError:
                continue
            stamp = CLOCK()
            if stamp >= finish:
                break
            require(len(packet) in (160, HEADER.size), "unknown packet")
            g, t, depth = HEADER.unpack_from(packet)
            require((g, t) in trace and depth < 10, "unknown item")
            lane_data = trace[g, t][depth]
            delta = stamp-(start+g*STEP)
            parent, next_v = PATH[t][depth:depth+2]
            if len(packet) == 160:
                require(source == addr[parent] and v in CHILDREN[t, depth], "wrong data peer")
                body = packet[HEADER.size:]
                require(body == data[g], "bad body")
                require(((t, depth, v), g) in current, "unexpected data")
                bump(g, t, "read")
                require(sock.sendto(packet[:HEADER.size], source) == HEADER.size, "response length")
                if v == next_v:
                    require(lane_data[1] is None, "duplicate data")
                    lane_data[1] = delta
                    if depth < 9:
                        offer(g, t, depth+1, body)
                    elif play:
                        viewer.receive(g, stamp, body)
            else:
                require(v == parent, "wrong response peer")
                child = reverse[source]
                edge = (t, depth, child)
                require((edge, g) in current, "unexpected response")
                slot, launched = current.pop((edge, g))
                free[edge][slot] = launched + busy*MS
                bump(g, t, "ack")
                if child == next_v:
                    lane_data[2] = delta
                push(edge)
    extra = {"writes": viewer.writes, "reserve": reserve} if play else {}
    return dict(swap=swap, busy=busy, stop=stop, mode=mode, slots=slots, peak=peak, totals=totals, **extra,
                hops=[ [trace.get((g, t)) for t in (0, 1)] for g in range(-WARM, COUNT)])


def summarize(row):
    swap, busy, stop, mode = (row[k] for k in ("swap", "busy", "stop", "mode"))
    require(len(row["hops"]) == WARM+COUNT and len(row["totals"]) == 2, "short run")
    slots = row.get("slots", 1)
    require(slots in (1, 2), "window")
    prev = defaultdict(list)
    arrivals, planned, sent, sent_ack, blocked = [], [0, 0], [0, 0], [0, 0], [0, 0]
    for g, paths in enumerate(row["hops"], -WARM):
        require(len(paths) == 2, "lane count")
        schedule = dict(dispatch(mode, g, swap))
        for t, hops in enumerate(paths):
            require((hops is not None) == (t in schedule), "plan")
            if hops is None:
                continue
            require(len(hops) == 10, "depth")
            planned[t] += g >= 0
            ready = schedule[t]*MS
            for depth, (call, read, ack) in enumerate(hops):
                active = ready is not None and not stopped(g, t, depth, stop)
                if active and g >= 0:
                    sent[t] += len(CHILDREN[t, depth])
                if ready is not None and stopped(g, t, depth, stop):
                    blocked[t] += 1
                if call is not None:
                    require(active and ready <= call <= LIMIT, "premature or late dispatch")
                    occupied = [v for v in prev[t, depth] if v is None or v > g*STEP+call]
                    require(len(occupied) < slots, "credit reused too early")
                    occupied.append(None if ack is None else g*STEP+max(ack, call+busy*MS))
                    prev[t, depth] = occupied
                if read is not None:
                    require(call is not None and call <= read, "missing send")
                if ack is not None:
                    require(read is not None and read <= ack, "missing read")
                    sent_ack[t] += g >= 0
                ready = read
        if g >= 0:
            arrivals.append([None if not hops else hops[-1][1] for hops in paths])
    for t, counts in enumerate(row["totals"]):
        require(0 <= counts.get("ack", 0) <= counts.get("read", 0) <= counts.get("sent", 0) <= sent[t],
                "invalid fan-out counts")
        require(counts.get("sent", 0) + counts.get("expired", 0) <= sent[t],
                "fan-out exceeds offers")
        require(sent_ack[t] <= counts.get("ack", 0) and counts.get("stopped", 0) == blocked[t],
                "inconsistent responses or stops")
    extra = {k: row[k] for k in ("slots", "peak", "writes", "reserve") if k in row}
    if "peak" in extra:
        require(len(row["peak"]) == 2 and all(0 <= p <= slots for p in row["peak"]), "peak")
    return dict(swap=swap, busy=busy, stop=stop, mode=mode, totals=row["totals"], **extra,
                offered=sent, planned=planned, arrivals=arrivals)


def metrics(record):
    hits = [{i for i, v in enumerate(pair) if v is not None and 0 <= v <= LIMIT}
            for pair in record["arrivals"]]
    times = sorted(min(v for v in p if v is not None) for p in record["arrivals"]
                   if any(v is not None for v in p))
    return (sum(map(bool, hits)), sum(map(len, hits)), sum(len(x | y) == 2 for x, y in zip(hits, hits[1:])),
            sum(not (x or y) for x, y in zip(hits, hits[1:])),
            round(times[len(times)*95//100]/MS, 3) if times else None)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("run", "check", "compact"))
    p.add_argument("path", type=Path)
    p.add_argument("-o", type=Path)
    p.add_argument("--windows", action="store_true", help="run or read the paired dual-mode trial")
    p.add_argument("--play", action="store_true", help="apply paced snapshots on the actual clock")
    p.add_argument("--guard", action="store_true", help="paired playout with a 0/3 ms wake-up reserve")
    args = p.parse_args()
    require(not (args.guard and args.play), "choose one playback batch")
    args.play = args.guard or args.play
    require(not (args.play and args.windows), "choose one batch")
    plan = guard_cases() if args.guard else play_cases() if args.play else window_cases() if args.windows else cases()
    if args.command == "run":
        with args.path.open("x", encoding="utf-8") as f:
            for i, case in enumerate(plan):
                record = run(*case)
                print(json.dumps(record, separators=(",", ":")), file=f, flush=True)
                summary = summarize(record)
                print(i+1, case, metrics(summary), write_metrics(summary) if args.play else "", flush=True)
    else:
        rows = list(map(json.loads, args.path.read_text(encoding="utf-8").splitlines()))
        order = [(r["swap"], r["busy"], r["stop"], r["mode"]) + ((r["slots"], "writes" in r) if args.play else (r["slots"],) if args.windows else ())
                 for r in rows]
        if args.guard:
            order = [(*q, r["reserve"]) for q, r in zip(order, rows)]
        else:
            require(all(r.get("reserve", 0) == 0 for r in rows), "wrong timing")
        require(order == plan and all(("writes" in r) == args.play for r in rows), "run order")
        if not args.windows:
            require(all(r.get("slots", 1) == 1 for r in rows), "wrong window")
        compact = [summarize(r) for r in rows]
        if args.command == "compact":
            with args.o.open("x", encoding="utf-8") as out:
                for r in compact:
                    print(json.dumps(r, separators=(",", ":")), file=out)
        for r in compact:
            print(r["swap"], r["busy"], r["stop"], r["mode"], *metrics(r), write_metrics(r) if args.play else "")


if __name__ == "__main__":
    main()
