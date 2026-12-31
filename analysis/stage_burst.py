"""Sensitivity of the C egress to handoff overlap. Synthetic accounting only."""
import csv
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage_example import observations
from stage_envelope import NS, BURST, audit, ceildiv, minimum_rate
from stage_reserve import require

HERE = Path(__file__).resolve().parent
MS = 10**6
SLOTS = HERE.parent/"research"/"visibility"/"clock-link"/"slots.csv"


def poses():
    with SLOTS.open(encoding="ascii", newline="") as f:
        rows = [int(r["start_ns"]) for r in csv.DictReader(f)
                if r["hz"] == "35" and r["group"] == "754"]
    require(len(rows) == 35 and rows == sorted(rows) and rows[-1] > NS, "pose slots")
    return rows


def share(total, count, index):
    return total*(index+1)//count - total*index//count


def schedule(mode, generations, prices, slots, batch_ms=0, split=False):
    """Four seconds, new side starts at generation 80, old stops after overlap."""
    require(mode in ("D", "T") and 0 <= generations <= 80, "overlap")
    require(not split or mode == "D", "two copies needed")
    require(batch_ms >= 0, "batch")
    jobs = []
    count = 80 if mode == "D" else 50
    for lap in range(4):
        for i, ns in enumerate(slots):
            jobs.append((lap*NS+ns, share(prices["pose"], 35, i), "friend", lap*35+i))
        for i in range(count):
            if mode == "D":
                ms, g = 25*(i//2), i//2
            else:
                ms, g = 20*i, 4*i//5
            gen = lap*40+g
            at = lap*NS+ms*MS
            if batch_ms:
                at = ceildiv(at, batch_ms*MS)*batch_ms*MS
            old, new = gen < 80+generations, gen >= 80
            if split and old and new:
                old, new = i%2 == 0, i%2 == 1
            for enabled, side in ((old, "A"), (new, "B")):
                if enabled:
                    jobs.append((at, share(prices[mode], count, i), side, gen))
    return sorted(jobs)


def trace(jobs):
    return [(t, n) for t, n, _, _ in jobs]


def margin(events, period):
    """Signed slack in ns for independent [0,J] shifts. None if total <= B."""
    prefix, left, prior = 0, 0, 0
    best = answer = None
    for end, n in events:
        prefix += n
        while prefix-prior > BURST:
            at, size = events[left]
            cost = prior*period - at
            best = cost if best is None else min(best, cost)
            prior += size
            left += 1
        if best is not None:
            slack = end - (prefix-BURST)*period + best
            answer = slack if answer is None else min(answer, slack)
    return answer


def horizon(mode, prices, slots, kib, jitter):
    """Largest whole number of duplicated stage generations with zero waiting."""
    p = ceildiv(NS, kib*1024)
    lo, hi = -1, 81
    while hi-lo > 1:
        g = (lo+hi)//2
        slack = margin(trace(schedule(mode, g, prices, slots)), p)
        if slack is None or slack >= jitter:
            lo = g
        else:
            hi = g
    return lo


def periodic(mode, prices, slots, paths):
    """Least integer B/s for a fixed one-second pattern repeated forever."""
    require(paths in (1, 2), "paths")
    jobs = schedule(mode, 40, prices, slots)
    # Select by logical index to keep the pose straddling the second boundary.
    block = [(at % NS, n) for at, n, kind, i in jobs
             if (kind == "friend" and 70 <= i < 105) or
             (kind != "friend" and 80 <= i < 120 and (paths == 2 or kind == "B"))]
    total = sum(n for _, n in block)
    require(total == prices["pose"] + paths*prices[mode], "period charge")
    twice = sorted(block+[(t+NS, n) for t, n in block])
    rate = minimum_rate(twice)
    return None if rate is None or total > NS else max(rate, ceildiv(NS, NS//total))


def summary():
    prices, slots = observations("all-kib"), poses()
    require(prices == dict(pose=24576, T=21504, D=26624), "updated prices")
    for mode in ("T", "D"):
        for case, g, batch in [("Cut", 0, 0), ("Overlap", 16, 0), ("Batch50", 16, 50),
                               ("Split", 16, 0)]:
            if case == "Split" and mode != "D":
                continue
            jobs = schedule(mode, g, prices, slots, batch, case == "Split")
            e = trace(jobs)
            twin = int(case == "Overlap")
            steady = periodic(mode, prices, slots, 1+twin) if not batch else None
            for k in (45 if mode == "T" else 50, 56, 66 if mode == "T" else 76, 112):
                r = audit(e, k)
                slack = margin(e, r["period_ns"])
                require(max(0, -slack) == r["wait_ns"], "inconsistent interval calculation")
                fields = {}
                if case == "Overlap":
                    for ms in (0, 1, 4):
                        fields[f"max_gen_J{ms}ms"] = horizon(mode, prices, slots, k, ms*MS)
                yield dict(mode=mode, case=case, kib=k, total_B=r["charged_bytes"],
                           stage_copies=len(jobs)-140, burst_B=r["needed_burst"],
                           wait_ns=r["wait_ns"], slack_ns=slack, min_Bps=r["min_Bps"],
                           repeat_Bps=steady, **{f"max_gen_J{ms}ms": fields.get(f"max_gen_J{ms}ms")
                                                for ms in (0, 1, 4)})


if __name__ == "__main__":
    rows = list(summary())
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
