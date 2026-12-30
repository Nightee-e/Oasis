"""Exact 40 Hz source / 90 Hz display checks, using integer time units."""
from fractions import Fraction
from math import gcd


def calendar(period, limit, wait):
    assert period <= limit <= 2*period and 0 <= wait < period
    denominator = period // gcd(period, limit)
    q = min(Fraction((n*limit + wait)//period, n) for n in range(1, denominator+1))
    length, count = q.numerator, q.denominator
    a = {k*length//count for k in range(count)}
    return length, a, {(i+1) % length for i in a}


def releases(received, period, limit, wait):
    # Only the current deadline and the last release are needed. D cancels.
    last = None
    for i, ok in enumerate(received):
        if ok:
            deadline = i*period
            last = deadline+wait if last is None else min(deadline+wait, last+limit)
            if last < deadline:
                raise ValueError("gap already exceeded before this deadline")
            yield i, last


def validate(period, limit, wait, expected):
    length, a, b = calendar(period, limit, wait)
    assert a | b == set(range(length)) and len(a) == len(b)
    assert Fraction(80*len(a), length) == expected
    count = 0
    for stable in (a, b):
        # The stable lane always arrives. Each other exclusive slot can be
        # present or missing. Duplicate copies cannot change this decision.
        slots = range(2*length)
        optional = [i for i in slots if i % length not in stable]
        for mask in range(1 << len(optional)):
            received = [i % length in stable for i in slots]
            for bit, i in enumerate(optional):
                received[i] = bool((mask >> bit) & 1)
            events = list(releases(received, period, limit, wait))
            assert [i for i, _ in events] == [i for i in slots if received[i]]
            assert all(0 <= t-i*period <= wait for i, t in events)
            assert all(0 < y-x <= limit for (_, x), (_, y) in zip(events, events[1:]))
            count += 1
    print(period, limit, wait, length, sorted(a), sorted(b), "copies/s", expected,
          "two-period cases", count)
    return count


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    rates = (80, Fraction(160, 3), 48, Fraction(320, 7), 45)
    assert sum(validate(9, 16, 2*i, rate) for i, rate in enumerate(rates)) == 32938
    validate(25_000_000, 40_000_000, 20_000_000, 50)
    assert 4*44_444_444 + 22_222_223 < 8*25_000_000
    validate(25_000_000, 43_750_000, 18_750_000, Fraction(320, 7))
