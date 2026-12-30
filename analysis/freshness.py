"""Verify the round-based age and update-gap model proposed in Oasis issue 2."""
from collections import Counter
from itertools import combinations_with_replacement, groupby


def limits(f, deadline, gap):
    counts = [0]
    for d in range(1, deadline + 1):
        counts.append(f * sum(1 + n for n in counts[-gap:]))
    return counts


def simulate(f, deadline, gap):
    counts = limits(f, deadline, gap)
    sizes = [1] + [b - a for a, b in zip(counts, counts[1:])]
    groups = {}
    total = 0
    for d in range(1, deadline + 1):
        width = f * sizes[d - 1]
        groups[d] = []
        for _ in range(min(gap, deadline - d + 1)):
            groups[d].append(range(total, total + width))
            total += width
    assert total == counts[-1]

    generation, refreshed = {}, {}
    for t in range(1, deadline + 3 * gap + 1):
        senders = {0: [-1]}
        for viewer, sample in generation.items():
            senders.setdefault(t - sample, []).append(viewer)
        sent = Counter()
        batch = {}
        for d in range(1, min(t, deadline) + 1):
            queue = groups[d]
            receivers = queue[(t - d) % len(queue)]
            assert len(receivers) == f * len(senders[d - 1])
            for i, dest in enumerate(receivers):
                src = senders[d - 1][i // f]
                sample = t if src == -1 else generation[src]
                assert src != dest and dest not in batch
                assert sample == t - d + 1 and sample > generation.get(dest, 0)
                sent[src] += 1
                batch[dest] = sample
        assert max(sent.values()) <= f
        for dest in batch:
            if dest in refreshed:
                assert t - refreshed[dest] <= gap
            refreshed[dest] = t
        generation.update(batch)
        if t >= deadline:
            assert len(generation) == total
            assert max(t - g + 1 for g in generation.values()) <= deadline
            assert max(t - r for r in refreshed.values()) < gap
    return total


def has_cycle(n, f, deadline, gap):
    # Independent small-instance oracle. No recurrence, no prescribed groups.
    # Each viewer is (age, rounds since last strictly newer display).
    types = [(a, h) for a in range(1, deadline + 1) for h in range(min(gap, a))]

    def successors(state):
        capacity = Counter({1: f})
        for age, _ in state:
            capacity[age + 1] += f
        blocks = [(s, len(list(group))) for s, group in groupby(state)]

        def assign(i, assigned):
            if i == len(blocks):
                yield tuple(sorted(assigned))
                return
            (age, idle), count = blocks[i]
            # New age k <= age implies the sender had age k-1 < age, never self.
            options = [(k, 0) for k in range(1, age + 1) if capacity[k]]
            if age < deadline and idle + 1 < gap:
                options.append((age + 1, idle + 1))
            for choice in combinations_with_replacement(options, count):
                used = Counter(k for k, h in choice if h == 0)
                if all(used[k] <= capacity[k] for k in used):
                    capacity.subtract(used)
                    yield from assign(i + 1, assigned + choice)
                    capacity.update(used)

        yield from assign(0, ())

    live, done = set(), set()

    def visit(state):
        if state in live:
            return True
        if state in done:
            return False
        live.add(state)
        if any(visit(child) for child in successors(state)):
            return True
        live.remove(state)
        done.add(state)
        return False

    return any(visit(state) for state in combinations_with_replacement(types, n))


if __name__ == "__main__":
    cases = [(f, d, g) for f in range(1, 4) for d in range(1, 6) for g in range(1, 7)]
    for f, d, g in cases:
        simulate(f, d, g)
    print("empty-start schedules:", len(cases))
    print("f=2 D=3 G=1,2,3:", [simulate(2, 3, g) for g in (1, 2, 3)])
    for f, d in ((1, 3), (2, 2)):
        for g in range(1, d + 1):
            n = limits(f, d, g)[-1]
            assert has_cycle(n, f, d, g)
            assert not has_cycle(n + 1, f, d, g)
            print("cycle exists at N, absent at N+1:", (f, d, g), n)
