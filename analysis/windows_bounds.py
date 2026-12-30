"""Reproduce the single-source bounds and the two-transfer safety check. Python 3.9+."""
from collections import Counter, deque
from fractions import Fraction
from itertools import permutations


def hot_stream(count, generations=12):
    # Three rounds per generation. Alternate two disjoint six-person relay groups.
    arrivals = [[] for _ in range(count)]
    for t in range(generations + 2):
        batch = []
        for age in range(3):
            g = t - age
            if not 0 <= g < generations:
                continue
            first = 6 * (g % 2)
            if age == 0:
                batch.extend((-1, first + i, g) for i in range(2))
            elif age == 1:
                batch.extend((first + i // 2, first + i + 2, g) for i in range(4))
            else:
                batch.extend((first + i % 6, i, g) for i in range(count)
                             if i // 6 != g % 2)
        assert max(Counter(src for src, _, _ in batch).values()) <= 2
        for src, _, g in batch:
            assert src == -1 or any(old == g for _, old in arrivals[src])
        for _, dest, g in batch:
            arrivals[dest].append((t, g))
    updates = []
    for packets in arrivals:
        assert sorted(g for _, g in packets) == list(range(generations))
        assert all(0 <= t - g <= 2 for t, g in packets)
        latest = {}
        for t, g in packets:
            latest[t] = max(g, latest.get(t, -1))
        high, fresh = -1, 0
        for g in latest.values():
            if g > high:
                high, fresh = g, fresh + 1
        updates.append(fresh)
    return Counter(updates)


def audience_bounds():
    # Independent model inputs, not deployment measurements.
    copies, hop, deadline = 2, Fraction(5, 1000), Fraction(30, 1000)
    samples, polls = 60, 120
    required = Fraction(95, 100)

    def viewers(age):
        return (1 + copies) ** (age // hop) - 1

    # A single sample contributes receiver-seconds until it expires.
    area = sum(viewers(k * hop) * min(hop, deadline - k * hop)
               for k in range(deadline // hop + 1))
    # Give every sample the most favorable common poll phase, including the deadline.
    poll_sum = sum(viewers(deadline - Fraction(k, polls))
                   for k in range(int(deadline * polls) + 1))
    continuous = samples * area
    discrete = Fraction(samples, polls) * poll_sum
    return viewers(deadline), continuous, continuous // required, discrete, discrete // required


def explore(fault=None):
    # One player. Even epochs belong to A, odd epochs to B.
    # A writer is an epoch whose writes can still take effect at its world.
    start = (0, "active", frozenset({0}), True)
    queue = deque([(start, ())])
    seen = {start}
    stale = duplicate = None
    while queue:
        (epoch, phase, writers, quorum), trace = queue.popleft()
        if stale is None and not writers <= {epoch}:
            stale = trace
        if duplicate is None and len({e % 2 for e in writers}) > 1:
            duplicate = trace

        def add(label, e=epoch, p=phase, w=writers, q=quorum):
            state = (e, p, frozenset(w), q)
            if state not in seen:
                seen.add(state)
                queue.append((state, trace + (label,)))

        add("lose quorum" if quorum else "restore quorum", q=not quorum)
        if quorum and epoch < 2 and phase == "active" and epoch in writers:
            add("prepare", p="prepared")
        if phase == "prepared":
            add("drain and fence", p="sealed", w=writers - {epoch})
        if quorum and phase in ("prepared", "sealed"):
            add("confirmed abort", p="aborted", w=writers | {epoch})
        if quorum and phase == "sealed":
            add("commit; reply may be lost", e=epoch + 1, p="active")
        if quorum and phase == "active" and epoch:
            add("observe current commit", w=writers | {epoch})
        if fault == "timeout" and epoch:
            add("old source resumes on timeout", w=writers | {epoch - 1})
        if fault == "replay" and epoch == 2:
            add("B accepts stale epoch 1 grant", w=writers | {1})
        if fault == "owner-only" and epoch == 2 and 2 in writers:
            add("A accepts old epoch 0 write", w=writers | {0})
    return seen, stale, duplicate


if __name__ == "__main__":
    for count in range(15, 19):
        updates = hot_stream(count)
        assert updates == {6: 6, 7: 6, 12: count - 12}
        print(count, "subscribers, distinct display updates per 12 generations:", updates)
    scores = [[10, 9], [9, 1]]
    assert [sum(scores[i][j] for i, j in enumerate(p)) for p in permutations(range(2))] == [11, 18]
    bounds = audience_bounds()
    assert bounds == (728, Fraction(537, 5), 113, 409, 430)
    print("single sample, time mean, time cap, poll mean bound, poll cap:", *bounds)
    states, stale, duplicate = explore()
    assert stale is None and duplicate is None
    assert (2, "active", frozenset({2}), True) in states
    assert (0, "aborted", frozenset({0}), True) in states
    assert (1, "active", frozenset(), False) in states
    print("reference states:", len(states), "no stale or simultaneous writers")
    for fault in ("timeout", "replay"):
        _, stale, duplicate = explore(fault)
        assert stale and duplicate
        print(fault, "->", " -> ".join(duplicate))
    _, stale, duplicate = explore("owner-only")
    assert stale and duplicate is None
    print("owner-only ->", " -> ".join(stale))
