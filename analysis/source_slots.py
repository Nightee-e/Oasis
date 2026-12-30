"""Check fixed-order two-lane source bounds in units of 0.25 ms."""


def offsets(h, r, cap):
    starts = []
    for j in range(200):
        release = (4*j//5)*100
        q = release
        if j:
            q = max(q, starts[-1]+h)
        if j >= 2*cap:
            q = max(q, starts[-2*cap]+r)
        starts.append(q)
        yield q-release


def bound(h, r, cap):
    if h > 80 or r > 160*cap:
        return float("inf")
    if cap == 1:
        return max(h, r-100, 3*r-400)
    assert cap == 2
    return max(h, 4*r-1200)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    checked = 0
    for cap in (1, 2):
        for h in range(81):
            for r in range(160*cap+1):
                # Longest paths split into single and 2*cap jumps.
                gain = max(0, r-2*cap*h)
                worst = max(n*h + n//(2*cap)*gain - 100*(4*n//5) for n in range(10*cap))
                assert max(offsets(h, r, cap)) == worst == bound(h, r, cap)
                checked += 1
        for h,r in [(81, 0), (0, 160*cap+1)]:
            assert bound(h, r, cap) == float("inf")
            assert max(offsets(h, r, cap)) > 80
    assert list(offsets(40, 140, 1)) == [0, 40, 40, 0, 0]*40
    assert list(offsets(80, 160, 1)) == [0, 80, 60, 40, 20]*40
    print(checked, "bounded cases plus four overloads, J and T checked")
