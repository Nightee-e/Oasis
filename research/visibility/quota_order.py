"""Worst ordering of two independent quota histograms for cyclic offsets 0..G-1."""
from collections import Counter
import csv
import sys


def heights(h, g, hist):
    values = [0] * (g + 1)
    for cap, n in hist.items():
        if type(cap) is not int or type(n) is not int or cap < 0 or n < 0:
            raise ValueError("invalid quota or multiplicity")
        values[min(g, cap)] += n
    if sum(values) != h:
        raise ValueError("histogram size")
    for j in range(g - 1, 0, -1):
        values[j] += values[j + 1]
    return values


def reach(h, g, x, t):
    """Number of targets incident to at least t of the x contiguous sources."""
    if x < t:
        return 0
    if x >= h - g + t:
        return h
    return x + g - 2 * t + 1


def worst(h, g, left, right):
    """Return the minimum possible maximum matching size and cut cardinalities."""
    if type(h) is not int or type(g) is not int or not 0 <= g <= h:
        raise ValueError("need 0 <= offsets <= regions per half")
    a, b = heights(h, g, left), heights(h, g, right)
    # Sum integer affine pieces on half-open intervals. Include x=0 and H.
    slope, constant = Counter(), Counter()
    def piece(start, stop, u, v):
        if start < stop:
            slope[start] += u
            slope[stop] -= u
            constant[start] += v
            constant[stop] -= v
    piece(0, h + 1, 0, 0)
    for t in range(1, g + 1):
        piece(0, a[t], -1, a[t])
        end = h - g + t
        c = b[t] - h + g - 2 * t + 1
        piece(max(t, 1 - c), end, 1, c)
        piece(end, h + 1, 0, b[t])
    changes = sorted(slope)
    u = v = 0
    answer = (h * g + 1, -1)
    for i, j in zip(changes, changes[1:]):
        u += slope[i]
        v += constant[i]
        x = i if u >= 0 else j - 1
        answer = min(answer, (u * x + v, x))
    size, x = answer
    # Smallest optimal number of right regions on the sink side.
    m = max((min(b[t], h - reach(h, g, x, t)) for t in range(1, g + 1)), default=0)
    check = sum(max(0, a[t] - x) + max(0, b[t] - m)
                + max(0, reach(h, g, x, t) + m - h) for t in range(1, g + 1))
    if check != size:
        raise ValueError("cut reconstruction")
    return size, x, m


def half_case(h, g, high):
    """Both halves have H/2 high regions. No capacity outside them."""
    if h < 2 * g or h % 2 or g % 2 or not 0 <= high <= g // 2:
        raise ValueError("need H even >= 2G, G even and high <= G/2")
    hist = Counter([0, high])
    groups, x, m = worst(h, g, {k: v * (h // 2) for k, v in hist.items()},
                          {k: v * (h // 2) for k, v in hist.items()})
    # High left [0,H/2), high right [0,G/2) plus [H/2+G/2,H).
    # Count exactly the intersected left intervals for the chosen offsets.
    lower = 0
    for offset in list(range(high)) + list(range(g - high, g)):
        lower += max(0, g // 2 - offset) + max(0, offset - g // 2)
    if lower != groups or lower != high * (g - high):
        raise ValueError("lower construction does not match cut")
    return groups, x, m


def examples():
    h, g = 500000, 1250
    for high in (0, 1, 17, 79, 200, 203, 306, 311, 595, 600, 625):
        low, x, m = half_case(h, g, high)
        top = high * (h // 2)
        yield h, g, high, x, m, low, low * 16, top, top * 16


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("half offsets high left_cut right_cut min_pairs min_positions max_pairs max_positions".split())
    writer.writerows(examples())
