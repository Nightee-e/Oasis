"""Bound whole-second high/low changes in the fixed D64 table. No live changes."""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from uniform_clock import (BYTE, G, HIGH, MS, PERIOD, TICK, blocks, read_table,
                           require, verify, write_table)

SECOND = 1000*MS
STEP = 64*BYTE


def moved(kind, at):
    j, offset = divmod(at, PERIOD)
    return kind == "pose" and j in (19, 39) and offset == 166*TICK


def split(plan, x):
    """Put x feedback colours before the third free bucket twice a second."""
    require(type(x) is int and 0 <= x <= 5000, "feedback count")
    pending = []
    for item in plan:
        start, kind, c, n, size, at, due = item
        if moved(kind, at):
            pending.append(item)
        elif pending:
            require(kind == "feedback" and c == 0 and n == 5000, "expected unsplit table")
            if x:
                yield pending[0][0], kind, c, x, size, at, due
            for old in pending:
                yield (old[0]+STEP*x, *old[1:])
            if x < n:
                yield start+STEP*x, kind, x, n-x, size, at, due
            pending.clear()
        else:
            yield item
    require(not pending, "missing feedback")


def measure(plan):
    """Max gap is the upper envelope of three integer affine functions."""
    rows = [[] for _ in range(G)]
    masks = [0]*G
    for start, kind, c, _, size, at, _ in plan:
        if kind == "pose":
            q = at//(100*TICK)
            rows[c].append((q, start+size*BYTE, int(moved(kind, at))))
            masks[c] |= 1 << q

    lines = {k:{} for k in ("high", "low", "down", "up")}
    missed = {k:0 for k in lines}

    def compare(k, first, after, wrap=False):
        q, a, p = first
        r, b, s = after
        gap = b-a+(SECOND if wrap else 0)
        require(gap > 0, "order")
        lines[k][s-p] = max(lines[k].get(s-p, 0), gap)
        missed[k] = max(missed[k], r-q-1+(90 if wrap else 0))
        return gap

    for g, row in enumerate(rows):
        tier = "high" if g < HIGH else "low"
        for a, b in zip(row, row[1:]):
            compare(tier, a, b)
        compare(tier, row[-1], row[0], True)
    limit = max(max(lines[t].values()) for t in ("low","high"))
    over = []
    pairs = 0
    for h in range(HIGH):
        for l in range(HIGH+(h-HIGH) % 4, G, 4):
            require(masks[l] & ~masks[h] == 0, "coverage")
            pairs += 1
            if compare("down", rows[h][-1], rows[l][0], True) > limit:
                over.append((h,l))
            compare("up", rows[l][-1], rows[h][0], True)
    return lines, missed, pairs, over


def envelope(lines, x):
    return {kind:max(b+s*x*STEP for s,b in slopes.items())
            for kind,slopes in lines.items()}


def best(lines):
    # Keep the old steady high-tier bound. Include both transition directions.
    bound = envelope(lines, 0)["high"]
    best_gap = None
    points = []
    for x in range(5001):
        value = envelope(lines, x)
        if value["high"] > bound:
            continue
        cost = max(value.values())
        if best_gap is None or cost < best_gap:
            best_gap, points = cost, []
        if cost == best_gap:
            points.append(x)
    require(points == list(range(points[0],points[-1]+1)), "interval")
    return points[0], points[-1], best_gap//9


def report(out, label, plan, size, delay):
    plan = list(plan)
    lines, missed, pairs, over = measure(plan)
    left, right, optimum = best(lines)
    for x in (0, 3500, 5000):
        candidate = list(split(plan, x))
        _, _, _, waits = verify(candidate, delay, charge=size)
        values = envelope(lines, x)
        require(waits == [values["high"], values["low"]], "static gaps")
        new, _, _, bad = measure(candidate)
        require(envelope(new, 0) == values, "transition gaps")
        out.writerow([label, size, delay, x, pairs, len(bad), *missed.values(),
                      *(v//9 for v in values.values()), left, right, optimum])


if __name__ == "__main__":
    out = csv.writer(sys.stdout, lineterminator="\n")
    if sys.argv[1:] == ["--emit"]:
        write_table(out, split(blocks(), 3500))
    else:
        out.writerow(("plan,bytes,delay_ns,split,pairs,down_over_static,"
                      "high_miss,low_miss,down_miss,up_miss,"
                      "high_ns,low_ns,down_ns,up_ns,min_split,max_split,best_ns").split(","))
        if len(sys.argv) == 2:
            with open(sys.argv[1], newline="", encoding="utf-8") as f:
                report(out, "external", read_table(csv.reader(f)), 596, 0)
        else:
            report(out, "base", blocks(), 596, 0)
            report(out, "wide", blocks(32, size=598), 598, 32)
