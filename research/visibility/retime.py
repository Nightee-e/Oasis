"""Minimize changed service ticks, fixing the selected generations and peak."""
import csv
import sys
from collections import Counter
from heapq import heappop, heappush
from pathlib import Path
from runpy import run_path
from shutil import copyfile

HERE = Path(__file__).resolve().parent
r = run_path(str(HERE / "rotated_age.py"))
check, verify, audit, pack = (r[k] for k in ("check", "verify", "audit", "pack"))
at, IDLE = r["core"]["at"], r["core"]["EMPTY"]
K, N, T = r["K"], r["N"], r["T"]
WIN = HERE.parents[1] / "analysis"
FIELDS = "input selection assigned miss worst run empty stale peak gap replaced retained moved changed dual".split()


def schedule(windows, old, slots):
    """Match jobs to ticks. Keep feasible old assignments, then augment by minimum cost."""
    period = len(slots)
    assigned = [[] for _ in slots]
    prices = [0] * period
    pos = {}
    todo = []
    for i, (a, b) in windows.items():
        if i in old and (old[i] - a) % period <= b - a:
            pos[i] = old[i]
            assigned[pos[i]].append(i)
        else:
            todo.append(i)
    todo.sort(key=lambda i: (windows[i][1] - windows[i][0], i))
    for root in todo:
        queue, prev = [], {}

        def relax(i, base):
            a, b = windows[i]
            for x in range(a, b + 1):
                t = x % period
                d = base + prices[t] + int(i in old and old[i] != t)
                if slots[t] and (t not in prev or d < prev[t][0]):
                    prev[t] = d, i
                    heappush(queue, (d, len(assigned[t]) == slots[t], t))

        relax(root, 0)
        while queue:
            d, full, t = heappop(queue)
            if d != prev[t][0]:
                continue
            if not full:
                break
            for i in assigned[t]:
                relax(i, d - prices[t] - int(i in old and old[i] != t))
        else:
            raise ValueError("no augmenting path")
        for s, (distance, _) in prev.items():
            prices[s] += max(0, d - distance)
        while True:
            _, i = prev[t]
            assigned[t].append(i)
            if i == root:
                pos[i] = t
                break
            t, pos[i] = pos[i], t
            assigned[t].remove(i)
    return pos, prices


def certificate(windows, old, slots, pos, prices):
    """A feasible calendar and the dual value suffice. No search is needed here."""
    period = len(slots)
    check(pos.keys() == windows.keys(), "wrong job set")
    check(len(prices) == period and min(prices) >= 0, "price vector")
    load = Counter(pos.values())
    check(all(load[t] <= n for t, n in enumerate(slots)), "overbooked")
    value = -sum(n * p for n, p in zip(slots, prices))
    for i, (a, b) in windows.items():
        t = pos[i]
        check(0 <= t < period and (t - a) % period <= b - a, "deadline")
        available = (x % period for x in range(a, b + 1))
        value += min(prices[s] + int(i in old and s != old[i]) for s in available if slots[s])
    moved = sum(old[i] != pos[i] for i in old.keys() & pos.keys())
    check(value == moved, "unclosed dual bound")
    return value


def retain_positions(data, slots, pos):
    """Within each tick keep every possible 11-bit entry in its original place."""
    groups = [[] for _ in slots]
    for i, tick in pos.items():
        groups[tick].append(i % K)
    plan = []
    for n, group in zip(slots, groups):
        check(len(group) <= n, "capacity")
        left = Counter(group)
        left[IDLE] += n - len(group)
        free = []
        for _ in range(n):
            g = at(data, len(plan))
            if left[g]:
                left[g] -= 1
                plan.append(g)
            else:
                free.append(len(plan))
                plan.append(IDLE)
        for h, g in zip(free, sorted(left.elements())):
            plan[h] = g
    return pack(plan)


def timing(age, phase):
    return {i: (100 * (i // K) + phase[i % K] + x - 10) % T for i, x in enumerate(age) if x}


def intervals(selected, phase, lag, peak):
    result = {}
    for i, included in enumerate(selected):
        if not included:
            continue
        d = next(x for x in range(1, 91) if selected[(i - x * K) % N])
        start = 100 * (i // K) + phase[i % K]
        end = min(62, peak - 10 - d * 100)
        check(lag[i] <= end, "empty job window")
        result[i] = (start + lag[i], start + end)
    return result


def make(base, win, out):
    out.mkdir()
    masks = r["read"](WIN / "win-peak.csv")
    phase = (base / "phases.bin").read_bytes()
    slots = (base / "slots.bin").read_bytes()
    _, service, phases, _ = r["core"]["p"]["J"]["pattern"](90, 3)
    check((slots, phase) == (bytes(service), bytes(phases)), "inputs")
    for name in ("phases.bin", "slots.bin"):
        copyfile(base / name, out / name)
    rows = []
    for gate in ("original", "early"):
        prefix = gate + "-rotated"
        data = (base / (prefix + ".bin")).read_bytes()
        name = prefix + "-bounds.bin"
        lag = (base / name).read_bytes()
        copyfile(base / name, out / name)
        check(data == pack(r["core"]["build"](phase, slots, lag)[0]), "expected original EDF")
        before = verify(data, phase, slots, lag)
        old = timing(before, phase)
        desired = r["selection"](masks, gate + "_peak")
        total, peak = r["global_bound"](gate, phase, slots, lag)
        cut, = [row for row in r["read"](HERE / "floor-cuts.csv") if row["name"] == prefix]
        bitmap = r["floors"]["decode"](cut["group_ranges"], K) + r["floors"]["decode"](cut["tick_ranges"], T)
        floor = r["floors"]["proof"](phase, slots, lag, bitmap)[-1]
        deficit = sum(max(0, floor - 90 + before[g::K].count(0)) for g in range(K))
        windows = intervals(desired, phase, lag, peak)
        pos, prices = schedule(windows, old, slots)
        optimized = retain_positions(data, slots, pos)
        (out / (prefix + ".bin")).write_bytes(optimized)
        (out / (prefix + "-prices.bin")).write_bytes(bytes(prices))
        for variant, raw in (("peak", (win / (prefix + ".bin")).read_bytes()), ("stable", optimized)):
            after = verify(raw, phase, slots, lag)
            stats = audit(after)
            check(bytes(map(bool, after)) == desired, "different choices")
            check(stats[:5] == [total, N - total, floor, 2, 0] and stats[6] == peak, "four bounds")
            actual = timing(after, phase)
            replaced = len(old.keys() - actual.keys())
            check(replaced == deficit and len(old) == total, "replacement count")
            kept = old.keys() & actual.keys()
            moved = sum(old[i] != actual[i] for i in kept)
            changed = sum(at(data, i) != at(raw, i) for i in range(N))
            check(changed >= moved + replaced, "entries")
            dual = ""
            if variant == "stable":
                dual = certificate(windows, old, slots, actual, prices)
                check(changed == replaced + dual, "table edit bound")
            rows.append([gate, variant, *stats, replaced, len(kept), moved, changed, dual])
    with (out / "retime.csv").open("x", encoding="ascii", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows([FIELDS, *rows])


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("retime.py PLANS WIN_PEAK NEW_DIRECTORY")
    make(*map(Path, sys.argv[1:]))
