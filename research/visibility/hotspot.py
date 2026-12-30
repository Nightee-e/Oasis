"""One source, no helpers. Pure mathematical witnesses; no I/O or real clocks.

Generation t is born at the start of round t and has age 1 at round end.
A copy is (sender, receiver, generation). Device 0 is the source. Everyone
else subscribes. Upload is f whole copies per device per round.
"""

from collections import Counter
from dataclasses import dataclass
from itertools import chain


def _positive(*numbers):
    if any(type(n) is not int or n < 1 for n in numbers):
        raise ValueError("expected positive integers")


def capacity(f, deadline, gap):
    """Tight cumulative upper bound. Uses integers only; no graph allocation."""
    _positive(f, deadline, gap)
    bounds = [0]
    window = 0
    for d in range(1, deadline + 1):
        window += 1 + bounds[d - 1]
        if d > gap:
            window -= 1 + bounds[d - gap - 1]
        bounds.append(f * window)
    return bounds[-1]


def groups(f, deadline, gap):
    """Size and period of cohorts first served at each age. Independent of capacity()."""
    _positive(f, deadline, gap)
    previous = [1]  # x[0] is the source
    for d in range(1, deadline + 1):
        yield f * previous[-1], min(gap, deadline - d + 1)
        previous.append(f * sum(previous[-gap:]))


def latest_schedule(f, deadline, gap, rounds):
    """Each cohort can compute its schedule from IDs and a shared round.

    All nodes start empty. Generation g>=0 reaches the age-d cohort at
    t=g+d-1. Senders come from the SAME generation's earlier cohorts.
    Enumerating all copies here is only for checking small instances.
    """
    queues = []
    first = 1
    for count, period in groups(f, deadline, gap):
        queues.append([range(first + p * count, first + (p + 1) * count)
                       for p in range(period)])
        first += period * count
    for t in range(rounds):
        sends = []
        for d in range(1, min(t + 1, deadline) + 1):
            g = t + 1 - d
            targets = queues[d - 1][t % len(queues[d - 1])]
            if d == 1:
                parents = [0]
            else:
                parents = list(chain.from_iterable(
                    queues[j - 1][(g + j - 1) % len(queues[j - 1])]
                    for j in range(max(1, d - gap), d)))
            if len(parents) * f != len(targets):
                raise ArithmeticError("cohort size mismatch")
            sends.extend((parents[i // f], v, g) for i, v in enumerate(targets))
        yield sends


def raw_schedule(f, deadline, rounds):
    """Every raw generation reaches f*(1+f)**(D-1) by D, possibly reordered.

    Keep the live forwarding sets for different generations disjoint.
    A recipient may take multiple incoming messages in one round.
    """
    _positive(f, deadline, rounds)
    subscribers = set(range(1, f * (1 + f) ** (deadline - 1) + 1))
    live = {}
    for t in range(rounds):
        sends, following = [], {}
        retained = set().union(*(s for g, s in live.items() if t - g + 1 < deadline))
        free = iter(sorted(subscribers - retained))
        for g, informed in [(t, {0})] + list(live.items()):
            final = t - g + 1 == deadline
            if final:
                targets = sorted(subscribers - informed)
            else:
                targets = [next(free) for _ in range(f * len(informed))]
                following[g] = (informed - {0}) | set(targets)
            parents = sorted(informed)
            if len(targets) != f * len(parents):
                raise ArithmeticError("incomplete generation")
            sends.extend((parents[i // f], v, g) for i, v in enumerate(targets))
        live = following
        yield sends


@dataclass(frozen=True)
class Observation:
    peak_age: float
    longest_gap: float
    raw_misses: int
    display_misses: int
    peak_sends: int


def check(schedule, n, f, deadline, *, latest_forwarding=False):
    """Replay end-of-round displays; count only generations whose deadlines elapsed.

    longest_gap includes the unfinished tail, using time since last refresh
    plus one. This catches starvation even if a final refresh never arrives.
    """
    _positive(n, f, deadline)
    nodes = range(n + 1)
    received = [set() for _ in nodes]
    displayed = [set() for _ in nodes]
    latest = [-1] * (n + 1)
    last_change = [-1] * (n + 1)
    peak_age = peak_sends = elapsed = longest = raw_misses = display_misses = 0
    for t, sends in enumerate(schedule):
        elapsed = t + 1
        received[0].add(t)
        latest[0] = t
        load = Counter(u for u, _, _ in sends)
        peak_sends = max(peak_sends, max(load.values(), default=0))
        if peak_sends > f:
            raise ValueError("uploader oversubscribed")
        # Validate the entire batch before updating any receiver.
        for u, v, g in sends:
            if u not in nodes or not 1 <= v <= n or u == v or g not in received[u]:
                raise ValueError("invalid or noncausal send")
            if latest_forwarding and g != latest[u]:
                raise ValueError("superseded generation forwarded")
        for _, v, g in sends:
            received[v].add(g)
            latest[v] = max(latest[v], g)
        for v in range(1, n + 1):
            if latest[v] >= 0 and latest[v] not in displayed[v]:
                displayed[v].add(latest[v])
                last_change[v] = t
            if elapsed >= deadline:
                if last_change[v] < 0:
                    peak_age = longest = float("inf")
                else:
                    peak_age = max(peak_age, elapsed - latest[v])
                    longest = max(longest, elapsed - last_change[v])
        if elapsed >= deadline:
            due = elapsed - deadline
            raw_misses += sum(due not in s for s in received[1:])
            display_misses += sum(due not in s for s in displayed[1:])
    if elapsed < deadline:
        raise ValueError("no complete deadline to check")
    return Observation(peak_age, longest, raw_misses, display_misses, peak_sends)


if __name__ == "__main__":
    for gap in (1, 2, 3):
        n = capacity(2, 3, gap)
        print("latest", gap, n, check(latest_schedule(2, 3, gap, 12), n, 2, 3,
                                      latest_forwarding=True))
    print("raw", 18, check(raw_schedule(2, 3, 12), 18, 2, 3))
