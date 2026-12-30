"""Re-time Win's four fixed selections, then bound peak age over *all* selections."""
from pathlib import Path
from runpy import run_path
from shutil import copyfile
import csv
import sys

HERE = Path(__file__).resolve().parent
floors = run_path(str(HERE / "floor_check.py"))
core = floors["core"]
K, T, N = core["K"], core["T"], core["N"]
check, pack, verify, audit = (core[k] for k in ("check", "pack", "verify", "audit"))
FIELDS = "input selection assigned miss worst run empty stale peak gap rejected kind first second need available".split()


def read(path):
    with path.open(encoding="ascii", newline="") as f:
        return list(csv.DictReader(f))


def selection(rows, key):
    check(len(rows) == K, "group count")
    mask = []
    for g, row in enumerate(rows):
        text = row[key]
        check(int(row["group"]) == g and len(text) == 23, "group/width")
        value = int(text, 16)
        check(0 < value < 1 << 90, "empty or out-of-range mask")
        mask.append(value)
    return bytes((m >> j) & 1 for j in range(90) for m in mask)


def charged_jobs(gate, phase, slots, lag):
    """Only jobs with a whole window inside a total-count cut can be dropped at optimum."""
    cuts = [[int(row[field]) for field in core["CUTS"][2:]]
            for row in read(HERE / "shared-cuts.csv")
            if (row["input"], row["bound"]) == (gate, "rotated")]
    lost = core["p"]["verify_cuts"](phase, slots, lag, 0, cuts)
    marked = [0] * T
    for num, (start, length, *_) in enumerate(cuts, 1):
        for t in range(start, start + length):
            marked[t % T] = num
    charged = set()
    for i, delay in enumerate(lag):
        r = i // K * 100 + phase[i % K]
        c = marked[(r + delay) % T]
        if c and all(marked[t % T] == c for t in range(r + delay, r + 63)):
            charged.add(i)
    check(len(charged) == sum(row[2] for row in cuts), "charged job set")
    return N - lost, charged


def pressure(gate, phase, slots, lag, charged, shift):
    """Test the proposed smaller age for three successive generations.

    All groups need at least one service in the first two generations or an
    early enough completion in the third. Count *distinct* jobs and ticks.
    """
    early = gate == "early"
    rejected = 358 if early else 355
    groups = range(418 if early else 448, 468, 2)
    first = 10 + shift // 100
    a, b = 1235 + shift, 1275 + shift
    required = set()
    if early:
        for i, delay in enumerate(lag):
            r = i // K * 100 + phase[i % K]
            if a <= r + delay and r + 62 < b and i not in charged:
                required.add(i)
    opportunities = set(range(a, b)) if early else set()
    for g in groups:
        for j in range(first, first + 3):
            i = j * K + g
            check(i not in required, "double-counted job")
            last = 62 if j < first + 2 else rejected - 310
            r = j * 100 + phase[g]
            for t in range(r + lag[i], r + last + 1):
                if slots[t]:
                    opportunities.add(t)
    required_count = len(required) + len(groups)
    capacity = sum(slots[t] for t in opportunities)
    check(required_count > capacity, "insufficient pressure")
    return rejected, required, required_count, capacity


def global_bound(gate, phase, slots, lag):
    total, charged = charged_jobs(gate, phase, slots, lag)
    if gate == "original":
        target, _, demand, capacity = pressure(gate, phase, slots, lag, charged, 0)
        check((demand, capacity) == (10, 8), "original bound")
        return total, target + 1
    seen = set()
    extra_loss = 0
    for shift in (0, 4500):
        target, jobs, demand, capacity = pressure(gate, phase, slots, lag, charged, shift)
        check((len(jobs), demand, capacity) == (125, 150, 148), "early bound")
        check(not seen.intersection(jobs), "overlapping extra losses")
        seen.update(jobs)
        extra_loss += demand - capacity
    check(total - extra_loss == 104994, "smaller peak's throughput ceiling")
    return total, target + 1


def fixed(ages, phase, slots, lag):
    lo, hi = 309, 372
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if floors["reorder"](ages, phase, slots, lag, mid) is None:
            lo = mid
        else:
            hi = mid
    plan = floors["reorder"](ages, phase, slots, lag, hi)
    check(plan is not None, "selection not feasible")
    witness = []
    check(floors["reorder"](ages, phase, slots, lag, lo, witness) is None, "smaller peak")
    raw = pack(plan)
    realized = verify(raw, phase, slots, lag)
    check(bytes(map(bool, realized)) == ages, "changed selection")
    stats = audit(realized)
    check(stats[6] == hi and stats[3] == 2 and stats[4] == 0, "observed peak/run")
    return raw, stats, [lo, *witness]


def make(base, out, win):
    masks = read(win)
    out.mkdir()
    for name in ("phases.bin", "slots.bin"):
        copyfile(base / name, out / name)
    phase = (base / "phases.bin").read_bytes()
    slots = (base / "slots.bin").read_bytes()
    _, expected_slots, expected_phase, _ = core["p"]["J"]["pattern"](90, 3)
    check((slots, phase) == (bytes(expected_slots), bytes(expected_phase)), "calendar")
    rows = []
    for gate in ("original", "early"):
        prefix = gate + "-rotated"
        name = prefix + "-bounds.bin"
        lag = (base / name).read_bytes()
        check(len(lag) == N and lag == lag[:K] * 90 and max(lag) <= 62, "lag")
        copyfile(base / name, out / name)
        total, bound = global_bound(gate, phase, slots, lag)
        cut, = [r for r in read(HERE / "floor-cuts.csv") if r["name"] == prefix]
        bitmap = floors["decode"](cut["group_ranges"], K) + floors["decode"](cut["tick_ranges"], T)
        ceiling = floors["proof"](phase, slots, lag, bitmap)[-1]
        for method in ("direct", "path"):
            ages = selection(masks, gate + "_" + method)
            raw, stats, witness = fixed(ages, phase, slots, lag)
            check((stats[0], stats[2]) == (total, ceiling), "total or group floor")
            check(stats[6] >= bound, "violated global bound")
            if method == "direct":
                check(stats[6] == bound, "bound not attained")
                (out / (prefix + ".bin")).write_bytes(raw)
            rows.append([gate, method, *stats, *witness])
    with (out / "rotated-age.csv").open("x", newline="", encoding="ascii") as f:
        csv.writer(f, lineterminator="\n").writerows([FIELDS, *rows])


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit("rotated_age.py PLANS NEW_DIRECTORY [WIN_ROTATED_CSV]")
    source = Path(sys.argv[3]) if len(sys.argv) == 4 else HERE.parents[1] / "analysis" / "win-rotated.csv"
    make(Path(sys.argv[1]), Path(sys.argv[2]), source)
