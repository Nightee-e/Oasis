"""One intervening cycle for each direction between two fixed rotated tables."""
import csv
from collections import Counter, deque
from itertools import accumulate
from pathlib import Path
from runpy import run_path
from shutil import copyfile
import sys

base = run_path(str(Path(__file__).resolve().with_name("shared_schedule.py")))
K, T, N = base["K"], base["T"], base["N"]
pack, verify, audit, check = (base[k] for k in ("pack", "verify", "audit", "check"))
CUT = 6033


def sequence(ages, g, first):
    return (ages[g::K] * 2)[first:first+90]


def balances(a, b, floor):
    # Old suffix and incoming prefix, for all 91 ways to split 90 generations.
    return list(accumulate((int(bool(y)) - int(bool(x)) for x, y in zip(a, b)),
                           initial=90 - a.count(0) - floor))


def minimum(a, b, first, floor):
    return min(min(balances(sequence(a, g, start), sequence(b, g, start), floor))
               for g, start in enumerate(first)) + floor


def fill(cut, phase, slots, a, b, lag, raw):
    prefix = list(accumulate(slots, initial=0))
    plan = [base["at"](raw, i) for i in range(N)]
    raised = audit(b)[2]
    floor = min(audit(a)[2], raised)
    first = [(cut+99-p)//100 for p in phase]
    margins, needs = [], []
    present = bytearray(map(bool, b))
    for g, start in enumerate(first):
        m = balances(sequence(a, g, start), sequence(b, g, start), floor)
        margins.append(m)
        if min(m) < 0:
            needs.append((m.index(-1), g))
    lower = sum(-min(margins[g]) for _, g in needs)
    recipients = {g for _, g in needs}
    paths = Counter()

    def interior(g, j):
        i = (first[g]+j) % 90 * K + g
        # Be conservative at the periodic boundary and the real transition.
        return (present[(i-K) % N] and present[(i+K) % N]
                and (j or a[(i-K) % N]) and (j != 89 or b[(i+K) % N]))

    def path(g, deadline):
        prev = {(g, j): None for j in range(deadline)
                if not present[(first[g]+j) % 90 * K + g]}
        queue = deque(prev)
        visited = set()
        while queue:
            w, j = queue.popleft()
            i = (first[w]+j) % 90 * K + w
            r = (first[w]+j)*100 + phase[w]
            for t in range(r+lag[i], min(r+63, cut+T)):
                if t in visited:
                    continue
                visited.add(t)
                for h in range(prefix[t % T], prefix[t % T+1]):
                    v = plan[h]
                    check(v != base["EMPTY"], "free opportunity at maximum total")
                    z = (t-phase[v])//100 - first[v]
                    if z < 0 or (v, z) in prev:
                        continue
                    prev[v, z] = w, j, h
                    if not interior(v, z):
                        continue
                    # Do not shift a loss onto another recipient. This also
                    # preserves every outgoing suffix of the bridge cycle.
                    if (v not in recipients and margins[v][90] > raised-floor
                            and min(margins[v][z+1:]) > 0):
                        return v, z, prev
                    queue.append((v, z))
        raise ValueError("search did not find a bridge")

    for _, g in sorted(needs):
        while min(margins[g]) < 0:
            v, z, prev = path(g, margins[g].index(-1))
            for k in range(z+1, 91):
                margins[v][k] -= 1
            present[(first[v]+z) % 90 * K + v] = 0
            steps = 0
            while prev[v, z] is not None:
                v, z, h = prev[v, z]
                plan[h] = v
                steps += 1
            check(v == g, "wrong beneficiary")
            paths[steps] += 1
            present[(first[g]+z) % 90 * K + g] = 1
            for k in range(z+1, 91):
                margins[g][k] += 1
    result = pack(plan)
    x = verify(result, phase, slots, lag)
    check(bytes(map(bool, x)) == present, "recovered assignments")
    seen = audit(x)
    profile = audit(b)
    check(seen[:5] == profile[:5] and seen[6:] == profile[6:], "steady profile")
    lost = sum(bool(u) and not v for u, v in zip(b, x))
    check(sum(paths.values()) == lost == lower, "replacement bound")
    left = minimum(a, x, first, floor)
    right = minimum(x, b, first, raised)
    check(left >= floor and right >= raised, "rolling minimum")
    check(max(paths) <= 2, "extend path report")
    return result, [*seen, len(needs), lower, lost, paths[1], paths[2], left, right]


def make(stable, out, split=False):
    out.mkdir()
    phase = (stable / "phases.bin").read_bytes()
    slots = (stable / "slots.bin").read_bytes()
    for name in ("phases.bin", "slots.bin"):
        copyfile(stable / name, out / name)
    ages = {}
    for gate in ("original", "early"):
        name = gate + "-rotated"
        lag = (stable / (name + "-bounds.bin")).read_bytes()
        raw = (stable / (name + ".bin")).read_bytes()
        ages[gate] = verify(raw, phase, slots, lag)
        copyfile(stable / (name + "-bounds.bin"), out / (name + "-bounds.bin"))
    keys = ("from to cut assigned miss worst run empty stale peak gap "
            "groups lower replacements one_step two_steps first_floor second_floor").split()
    with (out / "bridge-cycle.csv").open("x", newline="", encoding="ascii") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(keys)
        for old, new in (("original","early"), ("early","original")):
            name = new + "-rotated"
            raw = (stable / (name + ".bin")).read_bytes()
            lag = (stable / (name + "-bounds.bin")).read_bytes()
            cut = (1533 if new == "early" else 5133) if split else CUT
            data, result = fill(cut, phase, slots, ages[old], ages[new], lag, raw)
            (out / (name + ".bin")).write_bytes(data)
            writer.writerow([old, new, cut, *result])


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[3:] not in ([], ["--split"]):
        raise SystemExit("bridge_cycle.py STABLE NEW_FOLDER [--split]")
    make(Path(sys.argv[1]), Path(sys.argv[2]), len(sys.argv) == 4)
