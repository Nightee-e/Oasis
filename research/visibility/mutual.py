"""Mathematical witnesses for reciprocal visibility. Not a network protocol.

Use small integer device IDs 0..N-1. Candidate pairs have already passed
both directions' consent, link and deadline checks. Budgets include both
upstream and downstream. An undirected pair uses one slot at each endpoint.
"""

from functools import lru_cache
from itertools import combinations


def round_partner(n, round_id, player):
    """O(1) peer computation for a complete even-sized roster."""
    if n < 2 or n % 2 or not 0 <= player < n:
        raise ValueError("requires an even roster and a valid player")
    fixed = n - 1
    pivot = round_id % fixed
    if player == fixed:
        return pivot
    if player == pivot:
        return fixed
    return (2 * pivot - player) % fixed


def _matching(graph):
    """Tiny exhaustive oracle for *perfect* matching, not a scalable solver."""
    @lru_cache(None)
    def visit(remaining):
        if not remaining:
            return ()
        v = min(remaining, key=lambda i: len(graph[i] & remaining))
        for w in sorted(graph[v] & remaining):
            rest = visit(remaining - {v, w})
            if rest is not None:
                return ((v, w),) + rest
        return None
    return visit(frozenset(range(len(graph))))


def mutual(lower, upper, candidates, required=frozenset()):
    """Return a feasible pair set or None. No preference weights."""
    n = len(lower)
    if len(upper) != n or any(type(v) is not int or v < 0 for v in (*lower, *upper)):
        raise ValueError("invalid degree bounds")
    if any(not 0 <= a < b < n for a, b in candidates | required):
        raise ValueError("use canonical distinct device pairs with a < b")
    if not required <= candidates:
        return None
    graph = []

    def vertex():
        graph.append(set())
        return len(graph) - 1

    def connect(a, b):
        graph[a].add(b)
        graph[b].add(a)

    fixed = [0] * n
    for a, b in required:
        fixed[a] += 1
        fixed[b] += 1
    ports = [[] for _ in range(n)]
    pairs = {}
    for a, b in sorted(candidates - required):
        i, j = vertex(), vertex()
        ports[a].append(i)
        ports[b].append(j)
        connect(i, j)
        pairs[i, j] = (a, b)

    flexible = []
    for v, local in enumerate(ports):
        degree = len(local)
        lo = max(0, lower[v] - fixed[v])
        hi = min(degree, upper[v] - fixed[v])
        if lo > hi:
            return None
        for j in range(degree - lo):
            dummy = vertex()
            for p in local:
                connect(p, dummy)
            if j >= degree - hi:
                flexible.append(dummy)
    if len(graph) % 2:
        flexible.append(vertex())
    for a, b in combinations(flexible, 2):
        connect(a, b)
    matching = _matching(graph)
    if matching is None:
        return None
    matched = {tuple(sorted(edge)) for edge in matching}
    return frozenset(required) | {pair for ports, pair in pairs.items() if ports in matched}
