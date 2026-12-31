"""Necessary per-port cuts for periodic remote batches and local collection."""
from regional_clock import batches

# Representative depth, parity, number of left and right regions.
CLASSES = ((0,1,1,0),(1,0,50000,0),(1,1,49999,0),
           (6,0,200000,250000),(6,1,200000,250000))
PER_MS = 125000
REMOTE,LOCAL = 596,412
KEEP = 79


def public(depth,odd,period,incoming):
    jobs = list(batches(depth,odd,incoming,period,64))
    rate = sum(size*(1000//cycle) for _,_,size,cycle in jobs)
    # D has aligned 25 ms releases and 20 ms deadlines. Do not charge
    # separately phased feedback to these windows.
    burst = sum(size for at,d,size,cycle in jobs if cycle==25 and at==0 and d==20)
    return rate,burst


def repeated(burst,delay,shared):
    # Ninths of a millisecond. At 1 ms worst readiness, widen the shared
    # window by one tick to include a full local sampling period.
    ticks = 180-(8 if shared else 9)*delay
    spare = PER_MS*ticks//9-burst
    forced = 40-(90-KEEP)
    if shared:
        return 40*spare//(forced*(REMOTE+LOCAL))
    return 40*(spare//REMOTE)//forced


def rows(floor=0):
    # Compare the same integer floors as the average-only construction.
    # Up to 45, other groups add no mandatory work to the forty windows.
    if floor not in range(46):
        raise ValueError("expected a floor from 0 to 45")

    def quota(rate,charge):
        spare = 1000*PER_MS-rate-1250*floor*charge
        return None if spare<0 else spare//((KEEP-floor)*charge)

    for depth,odd,_,_ in CLASSES:
        t,_ = public(depth,odd,40,True)
        d,burst = public(depth,odd,25,True)
        row = [quota(t,REMOTE+LOCAL),quota(d,REMOTE)]
        for shared in (False,True):
            mean = quota(d,REMOTE+LOCAL if shared else REMOTE)
            for j in (0,1):
                row.append(None if mean is None else min(mean,repeated(burst,j,shared)))
        yield tuple(row)


def positions(table):
    def bound(column):
        if None in column:
            return None
        return 16*min(sum(cap*region[side] for cap,region in zip(column,CLASSES))
                      for side in (2,3))
    return tuple(bound(column) for column in zip(*table))


if __name__=="__main__":
    table = list(rows())
    print("T_shared_mean D_mean D0 D1 D0_shared D1_shared")
    for row in table:
        print(*row)
    print("floor, positions in each case (None means floor infeasible)")
    for floor in range(46):
        print(floor,*positions(rows(floor)))
