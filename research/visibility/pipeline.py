"""Periodic two-tree schedules, sender window envelopes and causal playout. Integer time."""
from heapq import heappush, heappop
from pathlib import Path
from runpy import run_path

Layout = run_path(str(Path(__file__).with_name("regional_routes.py")))["Layout"]
# Per-tree rate table: L generations, M calls, base generation spacing 25 ms.
CADENCES = {40: (2, 1), 45: (16, 9), 50: (8, 5), 80: (1, 1)}
MODES = ("dual", "legacy", "paced")


def dispatch(mode, g, swap=0):
    """Return logical tree and delay from generation, in ms. Also works for negative g."""
    if mode == "dual":
        return [(swap, 0), (1-swap, 0)]
    if mode == "legacy":
        return [(lane ^ swap, 0) for lane in (0, 1) if (g-lane) % 8 in (0, 1, 3, 4, 6)]
    if mode != "paced":
        raise ValueError("invalid mode")
    j = (5*g+3)//4
    return [((i % 2) ^ swap, 20*i-25*g) for i in range(j, j+1+(g % 4 == 0))]


def queue_delay(rate, constraints, step=25):
    """Exact worst extra wait for t[k]=step*floor(k*L/M). (window, busy) in integer ticks.

    Return None if unbounded. Constraints at all serial stages combine by convolution.
    Only the greatest required separation for each distance matters.
    """
    length, count = (4, 5) if rate == "joint" else CADENCES[rate]
    if type(step) is not int or step <= 0:
        raise ValueError("positive integral clock required")
    gaps = {}
    for p, r in constraints:
        if type(p) is not int or p < 1 or type(r) is not int or r < 0:
            raise ValueError("invalid window or service")
        gaps[p] = max(gaps.get(p, 0), r)
    costs = [(p % count, step*length*p - count*r) for p, r in gaps.items()]
    if any(weight < 0 for _, weight in costs):
        return None
    dist, todo = {0: 0}, [(0, 0)]
    while todo:
        d, i = heappop(todo)
        if d != dist[i]:
            continue
        for stride, weight in costs:
            dest = (i + stride) % count
            cand = d + weight
            if dest not in dist or cand < dist[dest]:
                dist[dest] = cand
                heappush(todo, (cand, dest))
    return max((step*((i*length) % count) - d)//count for i, d in dist.items())


def verify_joint():
    """Compare the shared-sender formulas on the entire quarter-ms grid."""
    for slots in (1, 2):
        for h in range(81):
            for r in range(160*slots+1):
                value = queue_delay("joint", [(1, h), (2*slots, r)], step=100)
                expected = max(h, r-100, 3*r-400) if slots == 1 else max(h, 4*r-1200)
                if value != expected:
                    raise ValueError((slots, h, r, expected, value))
        print("joint", slots, 81*(160*slots+1), "points")


def fifo(rate, stages, n=160, step=25):
    """Direct full-occupancy replay. One stage = (forward delay, ((window,busy),...))."""
    length, count = CADENCES[rate]
    ready = [step*(k*length//count) for k in range(n)]
    for delay, constraints in stages:
        sent = []
        for k, t in enumerate(ready):
            limits = [sent[k-p]+r for p, r in constraints if p <= k]
            sent.append(max([t]+limits))
        ready = [s+delay for s in sent]
    return [s-step*(k*length//count) for k, s in enumerate(ready)]


def playout(g, arrival, previous_present, deadline=250, ms=1, reserve=0):
    """One paced generation. Times in ticks (ms ticks per millisecond) relative to its generation.

    arrival is the first usable read, or None. At the early slot no future read is
    required. If no copy is ready when due, wait only until arrival or deadline.
    """
    if arrival is None or arrival > deadline:
        return None
    offset = dispatch("paced", g)[0][1]
    if g % 4 == 0 and previous_present:
        offset = 20
    return max(arrival, deadline+(offset-20)*ms-reserve)


def link_profile(region, incoming=False):
    """Count cross-region sends by (tree, depth of receiver), for a real dual-layout region."""
    layout = Layout("dual")
    counts = [[0]*10 for _ in (0, 1)]
    for node in range(10_000*region, 10_000*(region+1)):
        for lane in (0, 1):
            if incoming:
                p = layout.parent(node, lane)
                if p is not None and p//10_000 != region:
                    counts[lane][layout.depth(node, lane)-1] += 1
            else:
                children = layout.children(node, lane)
                if children:
                    counts[lane][layout.depth(node, lane)] += sum(c//10_000 != region for c in children)
    return counts


def bins(profile, hop=23, split=20):
    """Periodic arrival workload in packet units, measured at transfer eligibility."""
    period = 40
    events = [0]*period
    for lane, counts in enumerate(profile):
        for pos, n in enumerate(counts):
            events[(lane*split + pos*hop) % period] += n
    return events


def capacity(events, deadline):
    """Exact periodic FIFO rate in packets/ms, including the infinite-window limit."""
    from fractions import Fraction
    if deadline <= 0 or not events or min(events) < 0:
        raise ValueError("invalid workload")
    period = len(events)
    ans = (Fraction(sum(events), period), (None, None, sum(events)))
    for left, n in enumerate(events):
        if not n:
            continue
        size = 0
        for delta in range(period):
            size += events[(left+delta) % period]
            rate = Fraction(size, delta+deadline)
            if rate > ans[0]:
                ans = (rate, (left, delta, size))
    return ans


def equivalent_regions():
    """Upper prefix depth and group parity are the only inputs to each cross-count."""
    rr = run_path(str(Path(__file__).with_name("regional_routes.py")))
    yield 0, 1
    for depth in range(1, 6):
        counters = {}
        for r in range(10**(depth-1), 10**depth):
            k = rr["_early_group"](r)[0] % 2
            sample, n = counters.get(k, (r, 0))
            counters[k] = sample, n+1
        yield from counters.values()
    yield 100000, 450000
    yield 100010, 450000



# The last step has the largest individual bursts. Keep the sum at 230 ms.
BUDGET = (23, 24, 25, 23, 22, 23, 21, 22, 22, 25)
GUARD = (20,) + BUDGET[1:]


def jobs(profile, hops=BUDGET, reserve=5):
    if len(hops) != 10 or min(hops) <= reserve or reserve < 0:
        raise ValueError("expected ten positive transmission budgets")
    return sorted(((20*t + sum(hops[:d])) % 40, hops[d]-reserve, c)
                  for t, counts in enumerate(profile) for d, c in enumerate(counts) if c)


def fifo_rate(work):
    """Rate in packets per ms for periodic FIFO, earlier deadlines first within a tie."""
    from fractions import Fraction
    rate = Fraction(sum(n for _, _, n in work), 40)
    witness = None
    for i, (at, _, _) in enumerate(work):
        total = 0
        for k in range(i, i+len(work)):
            end, deadline, n = work[k % len(work)]
            total += n
            width = 40*(k//len(work)) + end - at + deadline
            required = Fraction(total, width)
            if required > rate:
                rate = required
                witness = at, width, total
    return rate, witness


def replay_fifo(work, rate, periods=5):
    """Independent work-conserving periodic replay using exact rational service."""
    from fractions import Fraction
    ready = Fraction(0)
    margin = None
    for j in range(periods):
        for at, allowed, count in work:
            t = at + j*40
            ready = max(t, ready) + Fraction(count)/rate
            left = t + allowed - ready
            margin = left if margin is None else min(margin, left)
    return Fraction(0) if margin is None else margin

def regional_report():
    from fractions import Fraction
    n = 0
    result = []
    for incoming in (False, True):
        totals = [0, 0]
        peak = improved = Fraction(0)
        for r, weight in equivalent_regions():
            if not incoming:
                n += weight
            profile = link_profile(r, incoming)
            for lane, counts in enumerate(profile):
                totals[lane] += weight*sum(counts)
            events = bins(profile)
            rate, witness = capacity(events, 18)
            if fifo_rate(jobs(profile, (23,)*10))[0] != rate:
                raise ValueError("constant deadline cross-check")
            optimum, _ = fifo_rate(jobs(profile))
            if replay_fifo(jobs(profile), Fraction(10010, 40)) < 0:
                raise ValueError("replay exceeded a deadline")
            early = jobs(profile, GUARD)
            if fifo_rate(early)[0] > Fraction(10010, 40) or replay_fifo(early, Fraction(10010, 40)) < 0:
                raise ValueError("guard budget missed")
            improved = max(improved, optimum)
            if rate > peak:
                peak = rate
                critical = r, witness, events
            print("in" if incoming else "out", r, weight, sum(events), max(events), float(rate*1280/1000))
        print("per tree", totals, "peak Mb/s", float(peak*1280/1000), "region/witness/bins", critical)
        print("retimed peak Mb/s", float(improved*1280/1000))
        result.append((totals, peak, improved))
    if n != 1_000_000 or any(totals != [5_000_949_999]*2 for totals, _, _ in result):
        raise ValueError("inconsistent totals")
    return result


if __name__ == "__main__":
    for rate in CADENCES:
        print(rate, [queue_delay(rate, [(p, 40)]) for p in (1, 2)])
    print("mixed", queue_delay(50, [(1, 38), (2, 79)]))
    verify_joint()
    regional_report()
