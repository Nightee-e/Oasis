"""Count blocked successors at the actual cut in a serial ingress lane."""
from bisect import bisect_right
from pathlib import Path
from runpy import run_path
import csv
import sys

rep = run_path(str(Path(__file__).with_name("ingress_repeat.py")))
BASE = rep["BASE"]
K, P = rep["K"], rep["P"]
HEADER = ("file trial prep mode metric group first length scheduled packed_late "
          "least_each peak_at_least distinct_at_least over_ms_at_least wait_ns_at_least").split()


def successors(times, i, cut):
    """If packing i finished strictly after cut, no later job started by cut."""
    stop = bisect_right(times, cut)
    if not 0 <= i < stop:
        raise ValueError("invalid service cut")
    delays = [cut + 1 - times[j] for j in range(i + 1, stop)]
    return len(delays), sum(t >= 1_000_000 for t in delays), sum(delays)


def bounds(items, k):
    """Only k delayed jobs are known. Minimize each statistic separately."""
    if not 0 <= k <= len(items):
        raise ValueError("late count")
    if not k:
        return (0,) * 5
    sizes, over, waits = (sorted(v) for v in zip(*items))
    return sizes[0], sizes[k - 1], sum(sizes[:k]), sum(over[:k]), sum(waits[:k])


def clocks(root, gate, mode):
    jobs = BASE["packets"](root, gate)
    extra = rep["optional"](root, gate, jobs)
    times = [[], []]
    records = [None] * (360 * K)
    if mode == 1:
        seq = BASE["cold_plan"](root, gate)
    elif mode == 0:
        seq = ((p.group % 2, lap * 90 + p.tick // 100, p.group, p.release + lap * P,
                p.release + lap * P, 0) for lap in range(4) for p in jobs)
    else:
        raise ValueError("unexpected order")
    for side, c, g, r, s, _ in seq:
        t = times[side]
        if (t and s < t[-1]) or s < r:
            raise ValueError("non-monotone lane or early launch")
        i = c % 90 * K + g
        p = jobs[i]
        mask, d = (1, p.due) if p.due else extra.get(i, (0, 0))
        if d:
            cut = d + c // 90 * P
            if not s <= cut < r + 8_000_000:
                raise ValueError("unexpected cut")
            records[c * K + g] = (side, len(t), mask, cut)
        t.append(s)
    return times, records


def audit(root, files):
    data = []
    for path in files:
        with path.open(encoding="ascii", newline="") as f:
            for item in csv.DictReader(f):
                if "rerouted" not in item or "cut_required" in item:
                    raise ValueError("expected the full-input ingress comparison")
                data.append((path.name, {k: int(v) for k, v in item.items()}))
    for prep, gate in enumerate(BASE["GATES"]):
        for mode in (0, 1):
            rows = [(name, r) for name, r in data if (r["prep"], r["mode"]) == (prep, mode)]
            if not rows:
                continue
            times, records = clocks(root, gate, mode)
            for name, r in rows:
                for prefix, length in (("w", 90), ("miss", r["miss_len"])):
                    g, first = r[prefix + "_group"], r[prefix + "_first"]
                    k = r[prefix + "_packed_late"]
                    if not (0 <= g < K and 0 <= first <= first + length <= 360):
                        raise ValueError("window")
                    witnessed = []
                    prior = -1
                    for c in range(first, first + length):
                        record = records[c * K + g]
                        if record is None:
                            continue
                        side, i, kind, cut = record
                        if kind != 1 and (prefix == "w" or (r["partial"] and kind != 3)):
                            continue
                        if times[side][i] <= prior:
                            raise ValueError("overlapping generations")
                        witnessed.append(successors(times[side], i, cut))
                        prior = cut
                    if len(witnessed) + r[prefix + "_unselected"] != length:
                        raise ValueError("selected set")
                    yield (name, r["trial"], prep, mode, prefix, g, first, length,
                           len(witnessed), k, *bounds(witnessed, k))


def case175(root):
    """Conditional on the 65 reported late completions, no inferred packet times."""
    times, records = clocks(root, "early", 1)
    selected = 0
    prior = -1
    for c in range(21, 91):
        row = records[c * K + 175]
        if row is None or row[2] == 2:
            continue
        lane, i, _, d = row
        s = times[lane][i]
        if s <= prior:
            raise ValueError("overlapping intervals")
        prior = d
        selected += 1
        yield c, lane, i, s, d, *successors(times[lane], i, d)
    if selected != 65:
        raise ValueError("reported and reconstructed selection disagree")


if __name__ == "__main__":
    out = csv.writer(sys.stdout, lineterminator="\n")
    if len(sys.argv) == 3 and sys.argv[1] == "--case175":
        out.writerow("cycle lane index start_ns cut_ns queued over_ms wait_ns".split())
        out.writerows(case175(Path(sys.argv[2])))
    elif len(sys.argv) >= 3:
        out.writerow(HEADER)
        out.writerows(audit(Path(sys.argv[1]), map(Path, sys.argv[2:])))
    else:
        raise SystemExit("ingress_wait.py KEPT INGRESS_CSV ... | --case175 KEPT")
