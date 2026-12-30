"""Exact small-instance reference for one snapshot of the direct, equal-rate model.

Keys are global device IDs. An edge (s, r) sends from s to r. 'quota' is
the requested exact service count AFTER checking device/user limits, not a
license to remove an unserved receiver. Scores are additive integers.
No relay, multicast, shared bottleneck, join discovery or runtime is modeled.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Dict, FrozenSet, Tuple

Edge = Tuple[str, str]


@dataclass(frozen=True)
class Optimum:
    selected: FrozenSet[Edge]
    utility: int
    upload_price: Dict[str, int]
    receiver_price: Dict[str, int]


@dataclass(frozen=True)
class Shortfall:
    receivers: FrozenSet[str]
    required: int
    available: int


def reserve(upload, quota, value, pinned):
    if any(type(v) is not int or v < 0 for d in (upload, quota) for v in d.values()):
        raise ValueError("budgets and quotas must be nonnegative integer counts")
    for (s, r), score in value.items():
        if s == r or s not in upload or r not in quota or type(score) is not int:
            raise ValueError("invalid candidate edge or score")
    if not pinned <= value.keys():
        raise ValueError("a required edge is unavailable")
    u, d = dict(upload), dict(quota)
    for s, r in pinned:
        u[s] -= 1
        d[r] -= 1
        if min(u[s], d[r]) < 0:
            raise ValueError("required edges alone exceed a budget")
    return u, d, {e: w for e, w in value.items() if e not in pinned}


def cut(u, d, edges, receivers):
    """A strict inequality required > available certifies infeasibility."""
    degree = Counter(s for s, r in edges if r in receivers)
    return Shortfall(frozenset(receivers), sum(d[r] for r in receivers),
                     sum(min(u[s], degree[s]) for s in u))


def verify(result, upload, quota, value, pinned=frozenset()):
    """Independent certificate check. Does not call the optimizer."""
    u, d, edges = reserve(upload, quota, value, pinned)
    if isinstance(result, Shortfall):
        return (result.receivers <= d.keys()
                and result.required > result.available
                and result == cut(u, d, edges, result.receivers))
    if not isinstance(result, Optimum) or not pinned <= result.selected <= value.keys():
        return False
    sent = Counter(s for s, r in result.selected)
    received = Counter(r for s, r in result.selected)
    if any(sent[s] > upload[s] for s in upload) or any(received[r] != quota[r] for r in quota):
        return False
    a, b = result.upload_price, result.receiver_price
    if a.keys() != u.keys() or b.keys() != d.keys():
        return False
    if any(type(x) is not int or x < 0 for x in a.values()) or any(type(x) is not int for x in b.values()):
        return False
    bound = (sum(value[e] for e in pinned)
             + sum(u[s] * a[s] for s in u) + sum(d[r] * b[r] for r in d)
             + sum(max(0, w - a[s] - b[r]) for (s, r), w in edges.items()))
    return result.utility == sum(value[e] for e in result.selected) == bound


@dataclass
class Arc:
    to: int
    back: int
    capacity: int
    cost: int


def _distances(graph, start=None):
    """Bellman-Ford. start=None supplies zero-cost links to all nodes."""
    dist = [0 if start is None or i == start else float('inf') for i in range(len(graph))]
    parent = [None] * len(graph)
    for _ in range(len(graph)):
        changed = False
        for i, arcs in enumerate(graph):
            if dist[i] == float('inf'):
                continue
            for arc in arcs:
                if arc.capacity and dist[arc.to] > dist[i] + arc.cost:
                    dist[arc.to] = dist[i] + arc.cost
                    parent[arc.to] = (i, arc)
                    changed = True
        if not changed:
            return dist, parent
    raise ArithmeticError("negative residual cycle")


def solve(upload, quota, value, pinned=frozenset()):
    """Successive shortest paths; returns an optimum or a deficient cut.

    Invalid mandatory reservations raise ValueError instead of silently
    relaxing a player's constraints. This is an offline oracle, not a
    production scheduler. Runtime O((1+sum(quota)) * V * E) for unit links.
    """
    u, d, edges = reserve(upload, quota, value, pinned)
    source, sink = 0, 1
    left = {s: j + 2 for j, s in enumerate(u)}
    right = {r: j + 2 + len(u) for j, r in enumerate(d)}
    graph = [[] for _ in range(2 + len(u) + len(d))]

    def add(i, j, cap, cost):
        arc = Arc(j, len(graph[j]), cap, cost)
        graph[j].append(Arc(i, len(graph[i]), 0, -cost))
        graph[i].append(arc)
        return arc

    for s in u:
        add(source, left[s], u[s], 0)
    candidates = {(s, r): add(left[s], right[r], 1, -w) for (s, r), w in edges.items()}
    for r in d:
        add(right[r], sink, d[r], 0)

    for _ in range(sum(d.values())):
        dist, parent = _distances(graph, source)
        if parent[sink] is None:
            return cut(u, d, edges, {r for r in d if dist[right[r]] == float('inf')})
        j = sink
        while j != source:
            i, arc = parent[j]
            arc.capacity -= 1
            graph[j][arc.back].capacity += 1
            j = i

    h, _ = _distances(graph)
    selected = frozenset(pinned) | frozenset(e for e, arc in candidates.items() if not arc.capacity)
    return Optimum(selected, sum(value[e] for e in selected),
                   {s: max(0, h[left[s]] - h[source]) for s in u},
                   {r: h[source] - h[right[r]] for r in d})


if __name__ == "__main__":
    uploads = dict(A=1, B=1)
    quotas = dict(X=1, Y=1)
    scores = {("A", "X"): 10, ("A", "Y"): 9, ("B", "X"): 9, ("B", "Y"): 1}
    for table in (scores, {k: v for k, v in scores.items() if k[0] == "A"}):
        answer = solve(uploads, quotas, table)
        print(answer, "verified =", verify(answer, uploads, quotas, table))
