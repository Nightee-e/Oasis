"""Steady byte budgets for one specified reciprocal friend per position.

The flexible matching below selects a subset of already fixed group pairs.
The selection is a certificate for average traffic only, not a timing schedule.
"""
from collections import Counter
from pathlib import Path
from runpy import run_path
import csv
import sys

ROUTES = run_path(str(Path(__file__).with_name("regional_routes.py")))
SIZE, EARLY, REGIONS = (ROUTES[k] for k in ("SIZE", "EARLY", "REGIONS"))
HALF, GROUPS, MEMBERS = REGIONS // 2, SIZE // 8, 8
TARGET, CHARGE, RATE = 79, 596, 125_000_000
WIDTH, OFFSET = 200, 920
KINDS = ("source", "early_even", "early_odd", "late_even", "late_odd")
HEADER = ("mode kind regions edges_a edges_b public_Bps max_groups left_groups "
          "full_required_bps max_charge_B").split()


def kind(r):
    if not 0 <= r < REGIONS:
        raise ValueError("region")
    if not r:
        return 0
    if r < EARLY:
        return 1 + ROUTES["_early_group"](r)[0] % 2
    return 3 + r // 10 % 2


def edges(i):
    if not 0 <= i < len(KINDS):
        raise ValueError("region class")
    odd = i in (0, 2, 4)
    upper = 9 if i == 0 else 10 if i <= 2 else 1
    scale = 1110 if i <= 2 else 1111
    return upper + scale * (5 - odd), upper + scale * (4 + odd)


def load(i, mode):
    a, b = edges(i)
    f = {"T": 25, "D": 40}[mode]
    return (a + b) * (160 + 64) * f + 2 * 64 * 2 * a


def capacity(i, mode):
    spare = RATE - load(i, mode)
    if spare < 0:
        raise ValueError("public traffic alone exceeds port")
    return min(GROUPS, spare // (TARGET * CHARGE))


def quotas(floor):
    """D, with at least floor batches in each group before assigning any upgrades."""
    if not 0 <= floor < TARGET:
        raise ValueError("floor")
    spare = [RATE - load(i, "D") - GROUPS * floor * CHARGE for i in range(5)]
    if min(spare) < 0:
        raise ValueError("not enough for this floor")
    return tuple(min(GROUPS, v // ((TARGET - floor) * CHARGE)) for v in spare)


def frontier():
    """Verify every block sum using the actual left classes, not independent region totals."""
    blocks = []
    for start in range(0, EARLY, WIDTH):
        counts = Counter(kind(r) for r in range(start, start + WIDTH))
        blocks.append(tuple(counts[j] for j in range(5)))
    late = (0, 0, 0, WIDTH // 2, WIDTH // 2)
    blocks += [late] * ((HALF - EARLY) // WIDTH)
    max_floor = min((RATE - load(i, "D")) // (CHARGE * GROUPS) for i in range(5))
    for floor in range(max_floor + 1):
        caps = quotas(floor)
        base = min(caps)
        room = 100 * (caps[3] + caps[4] - 2 * base)
        if base > OFFSET - WIDTH + 1 or OFFSET + WIDTH > GROUPS or max(caps) - base > 100:
            raise ValueError("residual construction not applicable")
        needs = [sum(n * (c - base) for n, c in zip(block, caps)) for block in blocks]
        if max(needs) > room:
            raise ValueError("overloaded right block")
        pairs = HALF * base + sum(needs)
        yield floor, *caps, max(needs[:EARLY // WIDTH]), room, pairs, pairs * 16


def extra(index, caps):
    """Use the high-capacity half in 100-position cycles, then the low half."""
    high, low = caps[4] - min(caps), caps[3] - min(caps)
    if not 0 <= index < 100 * (high + low):
        raise ValueError("right capacity exceeded")
    block, digit = divmod(index % 100, 10)
    return 20 * block + 10 * (index < 100 * high) + digit


def block(start, floor=0):
    """Residual group identifiers per left region in a complete block of 200."""
    if not 0 <= start < HALF or start % WIDTH:
        raise ValueError("left block")
    caps = quotas(floor)
    cursor = 0
    for j in range(WIDTH):
        demand = caps[kind(start + j)] - min(caps)
        if not 0 <= demand <= 100:
            raise ValueError("invalid residual")
        yield tuple(OFFSET + extra(i, caps) - j for i in range(cursor, cursor + demand))
        cursor += demand


def admitted(left, g, mode, floor=0):
    if mode not in ("T", "D") or not 0 <= left < HALF or not 0 <= g < GROUPS:
        raise ValueError("friend ID")
    if not 0 <= floor < TARGET:
        raise ValueError("friend ID")
    if mode == "T" or g < min(quotas(floor)):
        return True
    start = left - left % WIDTH
    return g in list(block(start, floor))[left - start]


def lookup(location, mode, floor=0):
    if not 0 <= location < REGIONS * SIZE:
        raise ValueError("location")
    r, pos = divmod(location, SIZE)
    g = pos // MEMBERS
    left = r if r < HALF else (r - HALF - g) % HALF
    right = HALF + (left + g) % HALF
    other = right if r < HALF else left
    return other * SIZE + pos, admitted(left, g, mode, floor)


def verify():
    base = min(quotas(0))
    counts = Counter()
    received = bytearray(HALF)
    for start in range(0, HALF, WIDTH):
        for j, group_ids in enumerate(block(start)):
            r = start + j
            i = kind(r)
            counts[i] += 1
            if len(set(group_ids)) != len(group_ids) or base + len(group_ids) != capacity(i, "D"):
                raise ValueError("left ownership")
            for g in group_ids:
                v = (r + g) % HALF
                if not base <= g < GROUPS or (v - g) % HALF != r:
                    raise ValueError("invalid pair")
                received[v] += 1
    total = sum(n * capacity(i, "D") for i, n in counts.items())
    if total != HALF * base + sum(received):
        raise ValueError("direction totals")
    left = counts.copy()
    for v, used in enumerate(received):
        i = kind(HALF + v)
        counts[i] += 1
        if base + used > capacity(i, "D"):
            raise ValueError("right capacity")
    for tree in (0, 1):
        if sum(n * edges(i)[tree] for i, n in counts.items()) != 5_000_949_999:
            raise ValueError("regional edge count")
    for mode in ("D", "T"):
        for i, label in enumerate(KINDS):
            public = load(i, mode)
            cap = capacity(i, mode)
            if mode == "T" and cap != GROUPS:
                raise ValueError("incomplete T allocation")
            yield (mode, label, counts[i], *edges(i), public, cap, left[i] * cap,
                   (public + GROUPS * TARGET * CHARGE) * 8, (RATE - public) // (GROUPS * TARGET))


if __name__ == "__main__":
    if sys.argv[1:] == ["--frontier"]:
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(("floor " + " ".join(KINDS) + " early_peak block_spare pairs_of_groups positions").split())
        writer.writerows(frontier())
    elif len(sys.argv) in (3, 4):
        print("partner,selected")
        partner, enabled = lookup(int(sys.argv[2]), sys.argv[1], int(sys.argv[3]) if len(sys.argv) == 4 else 0)
        print(partner, int(enabled), sep=",")
    elif len(sys.argv) == 1:
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(verify())
    else:
        raise SystemExit("room_ports.py [--frontier | T|D LOCATION [FLOOR]]")
