"""Replay completed deadlines with and without an already observed next read."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
MAC = HERE.parent / "research" / "visibility"
udp = runpy.run_path(str(MAC / "buffered_udp.py"))
P, D = udp["P"], udp["D"]


def reserves(length, count, slots):
    # Units of P/count. Propagate requirements backward from the next
    # mandatory generation. Adding one period must not change the answer.
    need = [0]*length
    for _ in range(length):
        previous = need.copy()
        for g in range(length):
            step = 1 if (g+1) % length in slots else 2
            assert (g+step) % length in slots
            need[g] = max(0, step*count-length + previous[(g+step) % length])
    for g, delay in enumerate(need):
        offsets = [j for j in range(1, length+1) if (g+j) % length in slots]
        assert len(offsets) == count
        assert delay == max([0]+[j*count-k*length for k, j in enumerate(offsets, 1)])
        assert delay < count
        # An observed g+1 is mandatory even when this lane would skip it.
        forced = sorted({1, *offsets})
        assert max(0, count-length + need[(g+1) % length]) == max(
            [0]+[j*count-k*length for k, j in enumerate(forced, 1)])
    return need


def replay(row):
    plan = udp["plans"][row["rate"]]
    first, m, length = row["first"], plan.scale, plan.length
    table = [reserves(length, m, {i for i in range(length) if r in plan.routes(i, first)})
             for r in (0, 1)]
    reads = udp["release"]["first_reads"](row["hops"])
    latest, breaks = plan.schedule(sorted(reads))
    candidates, earlier, with_next = {0, 1}, [], []
    for g, paths in enumerate(row["hops"][8:]):
        for r, path in enumerate(paths):
            if path and not any(delay <= D for delay, _ in path[3]):
                candidates.discard(r)
        if not candidates:
            return None
        if g in reads:
            reserve = max(table[r][g % length] for r in candidates)
            earlier.append(plan.deadline(g) + reserve*P)
            if g+1 in reads and reads[g+1] <= g*P+D:
                reserve = max(0, m-length + max(table[r][(g+1) % length] for r in candidates))
            with_next.append(plan.deadline(g) + reserve*P)
    assert not breaks and len(earlier) == len(with_next) == len(reads)
    assert all(x <= y <= z for x, y, z in zip(with_next, earlier, latest))
    for times in (earlier, with_next):
        assert all(0 < b-a <= plan.gap for a, b in zip(times, times[1:]))
    return [[t-m*read for t, read in zip(times, reads.values())]
            for times in (latest, earlier, with_next)]


def report(path):
    checked = list(udp["check"](path))
    groups = {}
    for line, result in zip(path.read_text(encoding="utf-8").splitlines(), checked):
        row = json.loads(line)
        waits = replay(row)
        assert bool(result["stable"]) == (waits is not None)
        if waits is None:
            assert row["case"] == "common"
            continue
        case = "stop" if row["case"].startswith("stop_") else row["case"]
        group = groups.setdefault((case, row["rate"]), [[], [], []])
        for total, sample in zip(group, waits):
            total.extend(sample)
    for (case, rate), (late, early, seen) in groups.items():
        scale = udp["plans"][rate].scale
        print(path.name, case, rate, len(late), "mean wait ms, latest, lanes, lanes+next",
              *(round(sum(w)/len(w)/scale/1e6, 6) for w in (late, early, seen)))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    report(HERE / "buffered-windows.jsonl")
    report(MAC / "buffered-mac.jsonl")
