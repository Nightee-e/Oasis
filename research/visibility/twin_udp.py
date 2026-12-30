"""Oasis two-hop measurement. Python >=3.9, standard library, loopback only.

Usage: python -I twin_udp.py run NEW.jsonl
       python -I twin_udp.py check NEW.jsonl
See twin-udp.md for the registered order, trace fields and measurement limits.
"""
import argparse
import heapq
import json
import random
import select
import socket
import struct
import time
from contextlib import ExitStack
from itertools import groupby
from pathlib import Path

MS = 1_000_000
STEP, DEADLINE = 25 * MS, 50 * MS
WARM, COUNT, SIZE = 8, 80, 160
CASES = ("clear", "stop_A", "stop_B", "common", "hold")
MODES = ("dual", "alternate")
IDS = range(-WARM, COUNT)
LOOP = "127.0.0.1"
# One process and a single monotonic timebase. Prefer the high-resolution clock
# on systems where monotonic_ns() is coarse.
now = time.perf_counter_ns


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def plan():
    for first in (0, 1):
        for case in (CASES if not first else reversed(CASES)):
            for mode in (MODES if not first else reversed(MODES)):
                yield first, case, mode


def routes(i, mode, first):
    preferred = first ^ (i % 2)
    return (preferred, preferred ^ 1) if mode == "dual" else (preferred,)


def stopped(i, case, path):
    return 24 <= i < 40 and case in ("common", "stop_" + "AB"[path])


def extra(i, case, path, first):
    if case == "hold" and path == first:
        return {16: 36, 48: 65, 64: 36}.get(i, 0) * MS
    return 0


def source():
    # Reproducible workload only. No payload exposed to the sink in advance.
    rng = random.Random(20261230)
    for i in IDS:
        yield struct.pack("!i", i) + rng.randbytes(SIZE - 4)


def measure(first, case, mode, consumer=None, route_fn=routes):
    with ExitStack() as stack:
        def endpoint():
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            sock.bind((LOOP, 0))
            sock.setblocking(False)
            return sock

        src, a, b, dst = [endpoint() for _ in range(4)]
        relays = (a, b)
        src_addr, dst_addr = src.getsockname(), dst.getsockname()
        addresses = (a.getsockname(), b.getsockname())
        packets, pending, hops, generated = {}, [], [], []
        payload = source()
        start = now() + (WARM + 1) * STEP
        cutoff = start + COUNT * STEP + 200 * MS

        def send(sock, data, target):
            require(sock.sendto(data, target) == SIZE, "short UDP send")
            return now()

        def forward(i, path, data):
            sent = send(relays[path], data, dst_addr)
            hops[i + WARM][path][2] = sent - (start + i * STEP)

        next_i, arrival = -WARM, 0
        while True:
            t = now()
            if consumer is not None:
                # The consumer only sees validated reads and this clock.
                # It has no access to the future fault plan or source data.
                alarm = consumer.poll(t - start, start, now)
            if t >= cutoff:
                # Keep every planned generation in the denominator, even
                # after a suspension. A null send is visibly unscheduled.
                break
            if pending and pending[0][0] <= t:
                _, i, path, data = heapq.heappop(pending)
                forward(i, path, data)
                continue
            if next_i < COUNT and t >= start + next_i * STEP:
                i = next_i
                next_i += 1
                packets[i] = next(payload)
                generated.append(now() - (start + i * STEP))
                row = [None, None]
                for path in route_fn(i, mode, first):
                    stamp = send(src, packets[i], addresses[path])
                    row[path] = [stamp - (start + i * STEP), None, None, []]
                hops.append(row)
                continue
            wake = cutoff if next_i == COUNT else start + next_i * STEP
            if pending:
                wake = min(wake, pending[0][0])
            if consumer is not None and alarm is not None:
                wake = min(wake, start + alarm)
            readable = select.select([a, b, dst], [], [], max(0, wake - now()) / 1e9)[0]
            for sock in readable:
                try:
                    data, peer = sock.recvfrom(SIZE + 1)
                except BlockingIOError:
                    continue
                stamp = now()
                if stamp >= cutoff:
                    break
                require(len(data) == SIZE, "unexpected packet size")
                i, = struct.unpack_from("!i", data)
                require(i in packets and packets[i] == data, "unmatched payload")
                offset = stamp - (start + i * STEP)
                if sock is dst:
                    require(peer in addresses, "unexpected relay")
                    path = addresses.index(peer)
                    lane = hops[i + WARM][path]
                    require(lane is not None and lane[2] is not None, "unexpected copy")
                    lane[3].append([offset, arrival])
                    arrival += 1
                    if consumer is not None and i >= 0:
                        consumer.receive(i, stamp - start, data)
                else:
                    require(peer == src_addr, "unexpected source")
                    path = relays.index(sock)
                    lane = hops[i + WARM][path]
                    require(lane is not None and lane[1] is None, "unexpected relay input")
                    lane[1] = offset
                    if stopped(i, case, path):
                        continue
                    wait = extra(i, case, path, first)
                    if wait:
                        heapq.heappush(pending, (stamp + wait, i, path, data))
                    else:
                        forward(i, path, data)
        for i in range(next_i, COUNT):
            generated.append(None)
            hops.append([[None, None, None, []] if p in route_fn(i, mode, first) else None
                         for p in (0, 1)])
        return generated, hops

def score(first, case, mode, generated, hops, route_fn=routes):
    """Rebuild the sink's decisions from the raw hop offsets, not the fault plan."""
    require(len(generated) == len(hops) == len(IDS), "incomplete trial")
    times, delivered = [], []
    prev_gen = None
    sent = forwarded = drops = missing_hops = 0
    for i, gen, row in zip(IDS, generated, hops):
        require(len(row) == 2, "need two path slots")
        if gen is not None:
            require(type(gen) is int and gen >= 0 and
                    (i == -WARM or (prev_gen is not None and i * STEP + gen >= prev_gen)),
                    "bad generation")
        prev_gen = None if gen is None else i * STEP + gen
        for path, lane in enumerate(row):
            require((lane is not None) == (path in route_fn(i, mode, first)), "wrong route")
            if lane is None:
                continue
            s, r, f, copies = lane
            stop = stopped(i, case, path)
            require((s is None and gen is None) or
                    (gen is not None and type(s) is int and s >= gen), "early source")
            require(r is None or (s is not None and type(r) is int and r >= s), "bad relay read")
            require(f is None or (not stop and r is not None and type(f) is int and
                                  f >= r + extra(i, case, path, first)), "bad relay send")
            for latency, order in copies:
                require(f is not None and type(latency) is int and latency >= f and
                        type(order) is int and order >= 0 and
                        i * STEP + latency < COUNT * STEP + 200 * MS, "bad sink read")
                times.append((order, i * STEP + latency, i, latency))
            if i >= 0:
                sent += s is not None
                forwarded += f is not None
                drops += stop and r is not None
                missing_hops += r is None or (not stop and not copies)
    times.sort()
    previous = None
    for rank, (order, instant, i, latency) in enumerate(times):
        require(order == rank and (previous is None or instant >= previous), "bad read order")
        previous = instant
        if i >= 0:
            delivered.append((instant, i, latency))

    # A dual event is due at its own deadline. On-time first arrivals may be
    # resequenced for that schedule. A snapshot can be used immediately but
    # must never roll back. Late first copies are logged, not applied.
    seen, accepted, fresh = set(), set(), []
    max_seen = newest = -1
    repeats = old = stale = late_copies = 0
    for instant, i, latency in delivered:
        late_copies += latency > DEADLINE
        if i in seen:
            repeats += 1
            continue
        seen.add(i)
        old += i < max_seen
        max_seen = max(max_seen, i)
        if latency > DEADLINE:
            continue
        accepted.add(i)
        if i > newest:
            newest = i
            fresh.append((instant, i))
        else:
            stale += 1

    flags = [i in accepted for i in range(COUNT)]
    double_miss = sum(not x and not y for x, y in zip(flags, flags[1:]))
    longest = max((len(list(g)) for ok, g in groupby(flags) if not ok), default=0)
    fresh_gaps = [b[0] - a[0] for a, b in zip(fresh, fresh[1:])]
    # Distinguish receipt order, ordered event playback opportunities and
    # snapshot freshness. Nothing here is a render or a hard real-time claim.
    events = [(i * STEP + DEADLINE, i) for i in sorted(accepted)]
    updates = events if mode == "dual" else fresh
    horizon = (COUNT - 1) * STEP + DEADLINE
    gaps = [b[0] - a[0] for a, b in zip(updates, updates[1:])]
    starts = [s for s, _ in updates] + [horizon]
    ages = [(end - i * STEP, end - i * STEP - generated[i + WARM])
            for (_, i), end in zip(updates, starts[1:])]
    slip = generated[WARM:]
    success = len(accepted) == COUNT if mode == "dual" else double_miss == 0
    return dict(on_time=len(accepted), late_first=len(seen - accepted), unseen=COUNT-len(seen),
                missed_pairs=double_miss, longest_missed=longest,
                copies=len(delivered), duplicates=repeats, late_copies=late_copies,
                reordered_first=old, stale_on_time=stale, applications=len(updates),
                source_packets=sent, relay_packets=forwarded, stopped=drops,
                unobserved_legs=missing_hops, payload_bytes=SIZE*(sent + forwarded),
                max_fresh_read_gap_ns=max(fresh_gaps, default=None),
                max_update_gap_ns=max(gaps, default=None),
                peak_nominal_age_ns=max((x for x, _ in ages), default=None),
                peak_actual_age_ns=max((y for _, y in ages), default=None),
                final_actual_age_ns=ages[-1][1] if ages else None,
                unscheduled=slip.count(None),
                max_generation_slip_ns=max((x for x in slip if x is not None), default=None),
                head_ns=starts[0], tail_ns=horizon-updates[-1][0] if updates else horizon,
                service_ok=success)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "check"))
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        info = time.get_clock_info("perf_counter")
        require(info.monotonic, "need monotonic counter")
        with args.trace.open("x", encoding="utf-8") as stream:
            for first, case, mode in plan():
                generated, hops = measure(first, case, mode)
                row = dict(version=1, first=first, case=case, mode=mode,
                           generated=generated, hops=hops)
                print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
                print(first+1, case, mode, "recorded", flush=True)

    rows = args.trace.read_text(encoding="utf-8").splitlines()
    require(len(rows) == len(list(plan())), "need all 20 trials")
    for line, (first, case, mode) in zip(rows, plan()):
        record = json.loads(line)
        require((record["version"], record["first"], record["case"], record["mode"])
                == (1, first, case, mode), "trial order mismatch")
        summary = score(first, case, mode, record["generated"], record["hops"])
        print(first+1, case, mode, json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
