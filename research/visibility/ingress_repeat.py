"""Block frequency bounds and four-period stress cases for the offline ingress order."""
from pathlib import Path
from runpy import run_path
from typing import NamedTuple
import csv
import sys

BASE = run_path(str(Path(__file__).with_name("ingress_order.py")))
K, T, B, NS, CAP, P = (BASE[k] for k in ("K", "T", "B", "NS", "CAP", "SECOND"))
N = 90 * K // 2
HEADER = ("gate order h_ns disturbed_stages delay_ns side first_index second_index "
          "slack_ns repeat_ns required_1 required_2 required_3 required_4 "
          "optional_full optional_access guard_miss").split()


def allowance(slack, count, period, h, distance, stages):
    """Pauses at an affected stage must be >= distance * count services apart."""
    if min(count, period, h, distance) < 1 or stages not in (1, 2):
        raise ValueError("invalid worker or separation")
    spare = period - count * h
    if slack < 0 or spare < 0:
        raise ValueError("nominal clock infeasible")
    return min(slack // stages, distance * spare)


class Task(NamedTuple):
    start: int
    target: int
    generation: int
    kind: int   # 0 unscheduled, 1 mandatory, 2 full optional, 3 optional in both
    actual: int


def optional(root, gate, rows):
    """Recover the true optional start, independent of the extra 54-tick target."""
    raw = (root / (gate + "-rotated.bin")).read_bytes()
    carry = list(map(int, (root / "carry.txt").read_text().split()))
    slots = (root / "slots.bin").read_bytes()
    phase = (root / "phases.bin").read_bytes()
    table = {}
    selected = set()
    index = 0
    for t, size in enumerate(slots):
        for k in range(size):
            byte, shift = divmod(11 * index, 8)
            index += 1
            g = (int.from_bytes(raw[byte:byte + 3], "little") >> shift) & 2047
            if g == 2047:
                continue
            age = (t - phase[g]) % 100
            c = (t - age) // 100 % 90
            key = c * K + g
            tick = t + T * (age > t)
            d = ((tick + 100) * B + carry[t] + 596 * k) * 1_000_000 // NS
            if key in selected or tick != rows[key].tick + age:
                raise ValueError("nominal ID")
            selected.add(key)
            if age < 54:
                if d != rows[key].due:
                    raise ValueError("mandatory cut changed")
            else:
                mixed = (g + c) % 2 == 0 and (500000 + (499999 + g) % 500000) % 3 != 0
                table[key] = (2 + int(mixed), d)
    counts = len(table), sum(kind == 3 for kind, _ in table.values())
    if counts != {"original": (686, 225), "early": (838, 262)}[gate]:
        raise ValueError("permission counts")
    return table


def expand(root, gate, mode):
    rows = BASE["packets"](root, gate)
    extra = optional(root, gate, rows)
    pool = BASE["order"](rows, "group")
    if mode == "group":
        plan = [(a - CAP, p, side) for side, lane in enumerate(pool)
                for p, a, b in BASE["profile"](lane, CAP)]
    elif mode == "backlog":
        _, merged = BASE["solution"](pool, CAP)
        plan = [(s, p, i % 2) for i, (s, p) in enumerate(merged)]
    else:
        raise ValueError("order")
    lanes = [[], []]
    seen = set()
    for s, p, side in plan:
        key = (p.tick // 100) * K + p.group
        origin = rows[key]
        if key in seen or s < p.release:
            raise ValueError("duplicate or early")
        seen.add(key)
        # Fold once by nominal start generation, retaining the service spill.
        start = s - (p.release - origin.release)
        target = origin.due or (p.tick + 154) * 1_000_000 // 9
        kind, actual = (1, target) if origin.due else extra.get(key, (0, 0))
        if actual and actual < target:
            raise ValueError("optional before guard")
        lanes[side].append(Task(start, target, p.tick // 100, kind, actual))
    for i, lane in enumerate(lanes):
        if len(lane) != N:
            raise ValueError("imbalanced lane")
        lanes[i] = sorted(Task(p.start + k * P, p.target + k * P, p.generation + 90 * k,
                               p.kind, p.actual + k * P if p.actual else 0)
                          for k in range(4) for p in lane)
        if any(b.start - a.start < CAP for a, b in zip(lanes[i], lanes[i][1:])):
            raise ValueError("worker spacing")
    return lanes


def replay(tasks, h, n, q, first, second):
    """Service indices never disappear. Failures do not cancel subsequent work."""
    a = b = 0
    next_a = first
    next_b = second if second >= 0 else len(tasks)
    required = [0] * 4
    full = mixed = guard = 0
    for i, (s, d, c, kind, actual) in enumerate(tasks):
        a = (a if a > s else s) + h
        if i == next_a:
            a += q
            next_a += n
        b = (b if b > a else a) + h
        if i == next_b:
            b += q
            next_b += n
        if b > d:
            if kind == 1:
                required[c // 90] += 1
            else:
                guard += 1
                if kind and b > actual:
                    full += 1
                    mixed += kind == 3
    return (*required, full, mixed, guard)


def cases(root):
    for gate in BASE["GATES"]:
        for mode in ("group", "backlog"):
            lanes = expand(root, gate, mode)
            base = min(p.target - p.start for lane in lanes for p in lane)
            for stages in (1, 2):
                q = 3_000_000 // stages
                threshold = (P - q) // N
                for h in (CAP, threshold + 1, threshold):
                    slack = base - 2 * h
                    limit = allowance(slack, N, P, h, 1, stages)
                    for side, lane in enumerate(lanes):
                        for k in range(4):
                            first = k * N // 4
                            second = (first + N // 2) % N if stages == 2 else -1
                            losses = replay(lane, h, N, q, first, second)
                            if q <= limit and any(losses):
                                raise ValueError("violation below guaranteed limit")
                            yield gate, mode, h, stages, q, side, first, second, slack, limit, *losses


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("ingress_repeat.py KEPT")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(cases(Path(sys.argv[1])))
