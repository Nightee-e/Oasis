"""Control-plane lookup only. Compare random relays and offline permutation planning."""
from collections import Counter
from fractions import Fraction
from itertools import permutations, product
from math import exp, factorial, log
from random import Random


def batch(base, digits, targets, relays):
    n = base ** digits
    slots = list(range(n))
    peak = 1
    for ends in (relays, targets):
        for power in reversed(range(digits)):
            scale = base ** power
            slots = [(here * base + end // scale % base) % n
                     for here, end in zip(slots, ends)]
            peak = max(peak, max(Counter(slots).values()))
        assert slots == ends
    return peak


def planned(base, digits, targets):
    """Offline edge coloring on small complete permutations, not an online directory."""
    n = base ** digits
    assert sorted(targets) == list(range(n))
    relay = [0] * n

    def split(ids, size):
        if size == 1:
            return
        width = size // base
        left = [[] for _ in range(width)]
        for i in ids:
            left[i % width].append(i)

        def augment(u, seen):
            for i in left[u]:
                v = targets[i] % width
                if v not in seen:
                    seen.add(v)
                    if v not in match or augment(match[v] % width, seen):
                        match[v] = i
                        return True
            return False

        for color in range(base):
            match = {}
            for u in range(width):
                assert augment(u, set())
            for i in match.values():
                left[i % width].remove(i)
                relay[i] = relay[i] * base + color
            split(match.values(), width)

    split(range(n), n)
    # Route both endpoints forward, then traverse the destination half in reverse.
    for ends in (range(n), targets):
        slots = list(ends)
        for power in reversed(range(digits)):
            slots = [(here * base + mid // (base ** power) % base) % n
                     for here, mid in zip(slots, relay)]
            assert len(set(slots)) == n
        assert slots == relay
    return relay


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O; checks require assertions")
    peaks = Counter(batch(2, 2, list(p), list(r))
                    for p in permutations(range(4)) for r in product(range(4), repeat=4))
    assert sum(peaks.values()) == 6144 and max(peaks) == 4
    print("four-slot batch peak histogram:", sorted(peaks.items()))
    # For digit reversal the first half of the destination is fixed by the source suffix.
    n = 10 ** 4
    reversal = [int(f"{i:04d}"[::-1]) for i in range(n)]
    direct = batch(10, 4, reversal, reversal)
    assert direct == 100
    rng = Random(42)
    mixed = batch(10, 4, reversal, [rng.randrange(n) for _ in range(n)])
    print("10,000 slots, peak direct vs one seeded two-phase batch:", direct, mixed)
    print("single-batch overflow probability upper bound:", float(Fraction(21 * 10**10, factorial(25))))
    for permutation in permutations(range(8)):
        planned(2, 3, permutation)
    planned(10, 4, reversal)
    print("offline: 40,320 permutations of 8 plus 10,000-slot reversal; peak 1")
    # One independent batch each 25 ms. Count ingress and egress over the entire day.
    mu, k = 20, 91
    tail = exp(k - mu - k * log(k / mu))
    print("day bound for >90 messages/slot/direction/step:", 2 * 10**10 * 86400 * 40 * tail)
