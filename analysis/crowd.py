"""Single-room bounds. Python 3.9+, standard library, no real network traffic."""
from fractions import Fraction
from itertools import combinations, product
from math import ceil, comb, dist, expm1, log, pi, sqrt


def mutual_expectation(n, k):
    # Each viewer independently chooses a uniform k-subset of the other n-1.
    return comb(n, 2) * Fraction(k, n - 1) ** 2


def check_pairs():
    # Exhaust all choices at small n, including k=n-1.
    for n in range(2, 6):
        for k in range(1, n):
            choices = [list(combinations([j for j in range(n) if i != j], k))
                       for i in range(n)]
            total = sum(sum(i in row[j] for i, picks in enumerate(row)
                            for j in picks if i < j) for row in product(*choices))
            assert Fraction(total, len(choices[0]) ** n) == mutual_expectation(n, k)


def check_tree():
    # For each 0/1 pattern, reduce in pairs and broadcast the same total back.
    for bits in product(range(2), repeat=8):
        row = bits
        steps = 0
        while len(row) > 1:
            steps += len(row)
            row = [a + b for a, b in zip(row[::2], row[1::2])]
        while len(row) < len(bits):
            row = [x for x in row for _ in range(2)]
            steps += len(row)
        assert row == [sum(bits)] * len(bits) and steps == 28


def check_nearest():
    # Tight 3D example: 12 small clusters on the rays of an icosahedron.
    phi = (1 + sqrt(5))/2
    rays = [(0, a, b*phi) for a, b in product((-1, 1), repeat=2)]
    directions = [p[j:]+p[:j] for p in rays for j in range(3)]
    for k in (1, 2, 4, 8, 16):
        points = [tuple(x*(1+i/(100*k)) for x in p)
                  for p in directions for i in range(k)]
        assert len(set(points)) == 12*k
        for p in points:
            distances = sorted(dist(p, q) for q in points if p != q)
            r = dist(p, (0, 0, 0))
            assert (k == 1 or distances[k-2] < r) and r < distances[k-1]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O; checks require assertions")
    check_pairs()
    check_tree()
    check_nearest()
    n, k, seconds = 10**10, 8, 10
    print("mutual pairs, expected vs coordinated:", float(mutual_expectation(n, k)), n*k//2)
    rounds = (n - 2 + k) // k
    assert rounds == 1_250_000_000
    print("all pairs once, years:", rounds * seconds / (365.25 * 86400))
    print("random one-way search, mean years:", (n-1)/k * seconds / (365.25 * 86400))
    print("area km^2 at 1/m^2, sector mean at 2/m^2, distinct patches:",
          n / 10**6, 2*pi*50**2*110/360, 2160**2 // (24*48))
    # Perfect decimal tree with n leaves. Logical transmissions include local hops.
    links = sum(10**level for level in range(1, 11))
    assert links == n + (n-1)//9 - 1 and n.bit_length() == 34
    print("tree links, messages/window, 64 B twice/s in Tb/s:", links, 2*links,
          2*links * 64 * 8 * 2 / 10**12)
    print("max leaf+relay load in bit/s per direction:", (10+1+1)*64*8*2)
    print("expected late at 1 ppm, maximum iid p for 99% all on time:",
          n/10**6, -expm1(log(.99)/n))
    stream = 100*8*30
    assert n*k*stream == 1_920_000_000_000_000
    print("one receiver at K=8 and K=N-1 in bit/s:", k*stream, (n-1)*stream)
    print("cross-cut, one stream/person each way in Tb/s:", n//2*stream / 10**12)
    print("30 Hz and 60 Hz zero-delay AoI P95 floor in ms:", 950/30, 950/60)
    print("far sweep in seconds, hypothetical days:", ceil((10_000-13)/12)/30,
          ceil((n-13)/12)/30/86400)
    # Per-direction reservations for synchronized bursts in disjoint capacity lanes.
    pose = k * 160 * 8 / .008
    stage = 10 * 160 * 8 / .020
    reaction = 12 * 64 * 8 / .020
    for count in (20, 90):
        control = count * 128 * 8 / .020
        print("four lanes, Mb/s per direction:", (pose+control+stage+reaction)/10**6)
