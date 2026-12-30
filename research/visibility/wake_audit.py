"""Reconstruct first-hop misses and application write gaps independently of guard_check.py."""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
import json

ROOT = Path(__file__).resolve().parents[2] / "analysis"
MS = 1_000_000
P, DEAD = 25*MS, 250*MS


def check(ok, why):
    if not ok:
        raise ValueError(why)


def load(batch, path=None):
    check(batch in ("guard", "wait", "mac"), "unknown experiment")
    if path is not None:
        paths = [path]
    elif batch == "mac":
        paths = [Path(__file__).with_name(f"wait-mac-{i}.jsonl") for i in (0,1)]
    else:
        paths = [ROOT / (batch+"-windows.jsonl")]
    rows = [json.loads(line) for src in paths for line in src.read_text(encoding="utf-8").splitlines()]
    shapes = [(busy, stop) for busy in (0, 35) for stop in (-1, 0, 1)]
    expected = []
    for swap in (0, 1):
        for j, (busy, stop) in enumerate(shapes if swap == 0 else reversed(shapes)):
            for reserve in ((0,3) if j % 2 == 0 else (3,0)):
                first = (swap + (busy > 0) + stop + 1 + (reserve > 0)) % 2
                for short in ([first, 1-first] if batch != "guard" else [None]):
                    expected.append((swap, busy, stop, reserve, short))
    check([(r["swap"],r["busy"],r["stop"],r["reserve"],r.get("short")) for r in rows] == expected,
          "group order")
    return rows


def trace(r):
    check(r["mode"] == "paced" and r["slots"] == 1 and r["peak"] == [1,1], "strategy")
    check(len(r["first_hop_ns"]) == 88 and len(r["arrivals"]) == len(r["writes"]) == 80, "length")
    plan = {(j*4//5, j%2 ^ r["swap"]): j*20*MS for j in range(-10, 100)}
    last = {}
    previous = False
    writes, gaps, idle = [], [], []
    counters = Counter()
    for g, first in enumerate(r["first_hop_ns"], -8):
        check(len(first) == 2, "first-hop record")
        source = g*P
        viable, sent, reads = 0, 0, []
        for t, path in enumerate(first):
            relay_stop = r["stop"] == t and 24 <= g < 40
            arrival = r["arrivals"][g][t] if g >= 0 else None
            slot = plan.get((g,t))
            check((path is None) == (slot is None), "dispatch differs")
            if arrival is not None:
                check(slot is not None and not relay_stop, "invalid viewer path")
            if path is None:
                continue
            viable += not relay_stop
            a, b, c = path
            if a is None:
                check(b is None and c is None and arrival is None, "delivery without call")
                counters["no_call"] += g >= 0
                continue
            check(slot <= source+a and a <= b <= c and a <= DEAD, "invalid response timing")
            ready = slot
            if t in last:
                old_g, call, ack = last[t]
                ready = max(ready, call+r["busy"]*MS, ack)
                if old_g >= 0:
                    gaps.append(source+a-call)
            check(source+a >= ready, "early reuse")
            if g >= 0:
                idle.append(source+a-ready)
            last[t] = g, source+a, source+c
            if not relay_stop:
                sent += 1
            if arrival is not None:
                check(arrival >= b, "viewer before first hop")
                if arrival <= DEAD:
                    reads.append(arrival)
        if g < 0:
            continue
        if not viable:
            counters["planned_absence"] += 1
        elif not sent:
            counters["none_started"] += 1
        elif not reads:
            counters["lost_downstream"] += 1
        write = r["writes"][g]
        check(bool(reads) == (write is not None), "write vs usable read")
        if reads:
            # Slots repeat as [0,20],15,10,5 ms relative to g.
            lag = (20 if previous else 0) if g%4 == 0 else 20-5*(g%4)
            target = (230 + lag - r["reserve"])*MS
            check(write >= max(target, min(reads)), "write before data or target")
            counters["after250"] += write > DEAD
            counters["late_read"] += min(reads) > target
            counters["on_time"] += 1
            writes.append(source+write)
        previous = bool(reads)
    check(sum(counters[k] for k in ("planned_absence","none_started","lost_downstream","on_time")) == 80,
          "generation balance")
    check(counters["no_call"] + len(idle) == 100, "first-hop volume")
    for x, y in zip(writes, writes[1:]):
        check(x <= y, "write order")
        counters["intervals"] += 1
        counters["over40"] += y-x > 40*MS
        counters["over4frames"] += (y-x)*90 > 4_000*MS
    return counters, gaps, idle


def report(batch, path=None):
    groups, paired = defaultdict(list), {}
    rows = load(batch, path)
    for r in rows:
        outcome = trace(r)
        groups[r["busy"],r.get("short")].append((r,outcome))
        paired[r["swap"], r["busy"], r["stop"], r["reserve"], r.get("short")] = outcome[0]["on_time"]
    results = {}
    for key, records in sorted(groups.items()):
        totals = Counter()
        gaps, waits = [], []
        cpu, elapsed = 0, 0
        for r, (counts, g, w) in records:
            totals.update(counts)
            gaps.extend(g)
            waits.extend(w)
            cpu += r.get("cpu_ns",0)
            elapsed += r.get("elapsed_ns",0)
        print(batch, key, dict(totals), "p50 gap, ready", median(gaps)/MS, median(waits)/MS,
              "over40", sum(v>40*MS for v in gaps), len(gaps), "cpu", 100*cpu/elapsed if elapsed else None)
        results[key] = totals
    if batch != "guard":
        for busy in (0, 35):
            diffs = [v-paired[a,b,c,d,0] for (a,b,c,d,e), v in paired.items() if e == 1 and b == busy]
            print("short minus default", busy, diffs)
    for short in ({None} if batch == "guard" else (0,1)):
        for reserve in (0,3):
            subset = [trace(r)[0] for r in rows if r.get("short") == short and r["reserve"] == reserve]
            print(short, reserve, dict(sum(subset, Counter())))
    return results


if __name__ == "__main__":
    report("guard")
    report("wait")
    report("mac")
