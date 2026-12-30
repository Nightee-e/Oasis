"""Control-plane lookup only. Exhaust a four-slot network, then evaluate a symbolic bound."""
from collections import Counter
from fractions import Fraction
from itertools import permutations, product
from math import factorial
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


if __name__ == "__main__":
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
