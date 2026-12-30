"""Concert sensitivity examples. No deployment defaults or network access."""

from collections import Counter
from fractions import Fraction
from itertools import combinations, product

from mutual import round_partner


def coverage(others, seats, slots):
    """Exact maximum of the minimum number of distinct partners seen per person.

    Fixed complete eligible group. At most two rotating mutual seats per person.
    All sessions take one indivisible slot. Ignore control and network cost.
    """
    if others < 1 or seats not in (0, 1, 2) or slots < 0:
        raise ValueError("expected Q >= 1, 0 <= h <= 2, nonnegative slots")
    n = others + 1
    if seats == 1 and n % 2:
        return min(others, slots * (n - 1) // n)
    return min(others, seats * slots)


def peers(n, h, slot, player):
    """Infinite local rotation that attains coverage() up to first full coverage."""
    if h == 0:
        return set()
    if h == 1:
        other = round_partner(n + (n % 2), slot, player)
        return {other} if other < n else set()
    if h != 2:
        raise ValueError("at most two rotating seats in this example")
    if n % 2:
        delta = 1 + slot % (n // 2)
        return {(player + delta) % n, (player - delta) % n}
    return {round_partner(n, 2 * slot + j, player) for j in range(2)}


def first_full(others, seats):
    if seats == 0:
        return None
    if seats == 1 and others % 2 == 0:
        return others + 1
    return (others + seats - 1) // seats


def sensitivity():
    for k in (1, 2, 4, 8, 16):
        for h in range(min(2, k) + 1):
            for q in (3, 10, 100, 1000, 10**10 - 1):
                full = first_full(q, h)
                yield (k, h, k - h, q, coverage(q, h, 6), coverage(q, h, 60),
                       None if full is None else 10 * full)


# Undirected unit capacities represent symmetric full-duplex paired streams.
NODES = frozenset(range(5))
HUBS = (0, 1)
LEAVES = (2, 3, 4)
LINKS = tuple(product(HUBS, LEAVES))
DEMANDS = (HUBS,) + tuple(combinations(LEAVES, 2))


def cuts():
    """Exactly one representative per nontrivial unordered cut."""
    for mask in range(1, 1 << 4):
        side = {i + 1 for i in range(4) if mask & 1 << i}
        def cross(edges):
            return sum((a in side) != (b in side) for a, b in edges)
        yield side, cross(DEMANDS), cross(LINKS)


def paths(start, end, visited=()):
    """Every simple path, including non-shortest options."""
    if start == end:
        yield ()
        return
    for edge in LINKS:
        if start not in edge:
            continue
        v = edge[0] if start == edge[1] else edge[1]
        if v not in visited:
            for suffix in paths(v, end, visited + (start,)):
                yield (edge,) + suffix


def integral_capacity():
    options = [[()] + list(paths(a, b)) for a, b in DEMANDS]
    best = 0
    for selection in product(*options):
        load = Counter(edge for path in selection for edge in path)
        if all(c <= 1 for c in load.values()):
            best = max(best, sum(bool(p) for p in selection))
    return best


def split_witness():
    """Route 3/4 of each demand, divided equally among its shortest paths."""
    load = Counter()
    for a, b in DEMANDS:
        short = [p for p in paths(a, b) if len(p) == 2]
        for path in short:
            for edge in path:
                load[edge] += Fraction(3, 4 * len(short))
    return load


if __name__ == "__main__":
    print("K,h,nonrotating_slots,Q,minimum_1min,minimum_10min,full_seconds")
    for row in sensitivity():
        print(",".join("never" if x is None else str(x) for x in row))
    print("cuts: (requests, capacity)", sorted((r, c) for _, r, c in cuts()))
    print("max indivisible pairs", integral_capacity())
    print("link loads at common fractional rate 3/4", split_witness())
