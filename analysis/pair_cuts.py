"""Least matchable fixed group pairs over permutations of two quota lists."""
from itertools import accumulate


def crossing(h,g,x,m):
    """Minimum number of edges from x left regions to m right regions."""
    lo,hi = max(0,x+g-h),min(x,g)
    extra = max(0,m-(abs(h-x-g)+1))
    ramp = min(extra,2*(hi-lo))
    return m*lo+(ramp+1)**2//4+(extra-ramp)*(hi-lo)


def worst(left,right,g):
    """Return minimum feasible maximum and witness cut sizes x and m."""
    h = len(left)
    if len(right)!=h or type(g)!=int or not 0<=g<=h or any(type(v)!=int or not 0<=v<=g
                                          for side in (left,right) for v in side):
        raise ValueError("equal halves and integer quotas in [0, group count] required")
    a = list(accumulate(sorted(left),initial=0))
    b = sorted(right)
    prefix = list(accumulate(b,initial=0))
    best = (a[-1],0,h)
    m = h
    for x in range(1,h+1):
        # Adding a left region never decreases any sorted right degree.
        # The last beneficial m can only move down as x increases.
        lo,hi = max(0,x+g-h),min(x,g)
        flat = abs(h-x-g)+1
        while m and min(hi,lo+max(0,m-flat+1)//2)>b[h-m]:
            m -= 1
        value = a[h-x]+prefix[h-m]+crossing(h,g,x,m)
        best = min(best,(value,x,m))
    return best


if __name__=="__main__":
    from shared_port import CLASSES, rows

    h,g = 500000,1250
    caps = [row[3] for row in rows(20)]
    high = min(caps)
    print("D split J1, floor 20, group pairs and cut sizes")
    for low in (0,1,high//2,high):
        side = [high,low]*(h//2)
        pairs,x,m = worst(side,side,g)
        print(low,high,pairs,x,m,"positions",16*pairs,"alternating",16*sum(side))
    left,right = ([k for k,region in zip(caps,CLASSES) for _ in range(region[s])]
                  for s in (2,3))
    pairs,x,m = worst(left,right,g)
    print("fixed class counts",caps,pairs,x,m,"positions",16*pairs)
