"""Check release ordering, gap decomposition and single-stop totals. No sockets."""
from collections import Counter
from itertools import product
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
MAC = HERE.parent / "research" / "visibility"
release = runpy.run_path(str(MAC / "release.py"))
P, D = 25_000_000, 50_000_000


def short_streams():
    # Delay in half-period units. 5 represents a missing generation.
    stats = Counter()
    for delays in product(range(6), repeat=7):
        if any(a == b == 5 for a, b in zip(delays, delays[1:])):
            continue
        reads = {i: i*P + d*(P//2) for i, d in enumerate(delays) if d < 5}
        times = release["ideal"](reads, "guard")
        assert all(max(reads[i], i*P+P) <= t <= i*P+D for i, t in times.items())
        events = list(times.items())
        stats["streams"] += 1
        for (i, a), (j, b) in zip(events, events[1:]):
            assert 0 <= b-a <= D
            if b == a:
                stats["same instant"] += 1
            if b-a == D:
                stats[f"limit at distance {j-i}"] += 1
    print(dict(stats))


def audit(path):
    print(path.name)
    stops = []
    for line, row in zip(path.read_text(encoding="utf-8").splitlines(), release["check"](path)):
        r = json.loads(line)
        reads = {}
        for i, lanes in enumerate(r["hops"][8:]):
            copies = [d for lane in lanes if lane for d, _ in lane[3] if d <= D]
            if copies:
                reads[i] = i*P + min(copies)
        assert len(reads) == row["on_time"]
        if r["case"].startswith("stop_") and r["mode"] == "alternate":
            stops.append(row)
        for kind, batches in r["batches"].items():
            target = {}
            for i, t in reads.items():
                due = i*P+D
                if kind == "guard" and i+1 in reads and reads[i+1] < due:
                    due = max(t, reads[i+1])
                target[i] = due
            writes = {i: t for t, ids in batches for i in ids}
            assert list(writes) == list(reads) and len(writes) == sum(len(ids) for _, ids in batches)
            lag = {i: t-target[i] for i, t in writes.items()}
            assert all(e >= 0 for e in lag.values())
            actual = row[kind + "_live"]
            assert sum(lag.values()) == actual["lag_sum_ns"]
            assert sum(t-reads[i] for i, t in writes.items()) == actual["wait_sum_ns"]
            distinct = list({t: i for i, t in writes.items()}.items())
            assert len(distinct) == actual["advances"]
            label = (r["first"]+1, r["case"], r["mode"], kind)
            if len(distinct) < len(writes):
                print(label, "merged", len(writes)-len(distinct))
            over = 0
            for (a, i), (b, j) in zip(distinct, distinct[1:]):
                gap = target[j]-target[i]
                assert b-a == gap + lag[j]-lag[i]
                if b-a > D:
                    over += 1
                    print(label, i, j, "ideal, lags, actual ns", gap, lag[i], lag[j], b-a)
            assert over == actual["intervals_over_2P"]
    assert len(stops) == 4
    for kind in ("fixed_ideal", "guard_ideal", "fixed_live", "guard_live"):
        data = [s[kind] for s in stops]
        writes = sum(r["writes"] for r in data)
        print(kind, "mean wait ns", round(sum(r["wait_sum_ns"] for r in data)/writes),
              "over", sum(r["intervals_over_2P"] for r in data),
              "max head, gap, age, overhang ns",
              *(max(r[k] for r in data) for k in ("head_ns", "max_gap_ns", "peak_age_ns", "overhang_ns")))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    short_streams()
    audit(MAC / "release-mac.jsonl")
    audit(HERE / "release-windows.jsonl")
