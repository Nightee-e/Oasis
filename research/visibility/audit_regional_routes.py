"""Exhaust the shallow layer and audit finite classes below it.

Run with python -I audit_regional_routes.py. No network, no global topology.
The class reduction and its assumptions are stated in regional-routes.md.
"""
from collections import Counter
from pathlib import Path
from runpy import run_path

rr = run_path(str(Path(__file__).with_name("regional_routes.py")))
Layout = rr["Layout"]
S = 10_000


def valid(condition, *context):
    if not condition:
        raise ValueError(context)


def ancestors(r, tree):
    """Independent decimal prefix oracle, excluding both the source and r."""
    digits = str(r)
    out = []
    for length in range(1, len(digits)):
        d = digits[:length]
        if tree == 1:
            alphabet = "123456789" if length == 1 else "0123456789"
            d = d[:-1] + alphabet[(alphabet.index(d[-1])+1) % len(alphabet)]
        out.append(int(d))
    return set(out)


def upper():
    base = Layout("alternate")
    dual = Layout("dual")
    edges = 0
    for g in range(10_000):
        members = [rr["_early_region"](g, j) for j in range(10)]
        early = set(members)
        valid(len(early) == 10, "group cardinality", g)
        for j, r in enumerate(members):
            valid(0 <= r < 100_000 and rr["_early_group"](r) == (g, j), "early index", r)
            x, y = ancestors(r, 0), ancestors(r, 1)
            valid(x.isdisjoint(y) and (x | y).isdisjoint(early), "early ancestry", r)
            # Check both participants in each early first-recipient swap.
            if r:
                for s in (0, rr["_swap"](r, 0)):
                    node = r*S + s
                    left, right = (dual.path(node, t) for t in (0, 1))
                    valid({a//S for a in left[1:-1]}.isdisjoint(b//S for b in right[1:-1]),
                          "early exchange", node)
            for t in (0, 1):
                parent = r*S
                children = base.children(parent, t)
                valid(len(set(children)) == len(children) == (10 if r else 9), "prefix degree", r)
                for child in children:
                    c, s = divmod(child, S)
                    valid(0 < c < 1_000_000 and s == 0 and base.parent(child, t) == parent,
                          "prefix inverse", r, child)
                    # Every top edge is tested against an independent prefix rule.
                    a = ancestors(c, t)
                    valid((max(a) if a else 0) == r, "prefix oracle", c, t)
                edges += len(children)
        for b in range(1, 10):
            prefix = rr["_late_prefix"](g, b)
            valid(10_000 <= prefix < 100_000 and rr["_early_link"](prefix) == (g, b),
                  "bridge index", g, b)
            # For any last digit both sets of shallower ancestors are unchanged.
            x, y = ancestors(10*prefix, 0), ancestors(10*prefix, 1)
            valid(x.isdisjoint(y) and (x | y).isdisjoint(early), "bridge ancestry", prefix)
            for j, r in enumerate(members):
                for tree in (0, 1):
                    expected = 10 * prefix + (j + tree) % 10
                    valid(base.parent(r*S + b, tree) == expected*S, "bridge", r, b, tree)
    valid(edges == 2 * 999_999, "top edges")
    print("upper: 1000000 region positions, 1999998 top edges, 1800000 entry links", flush=True)


def classes():
    # First two ordinary groups represent the two parity classes. The last
    # early group contains the source and all nine special reservations.
    for group, weight in [(0, 5000), (1, 4999), (9999, 1)]:
        for j in range(10):
            yield rr["_early_region"](group, j), weight
    for prefix in (10000, 10001):
        for j in range(10):
            yield 10*prefix + j, 45_000


def region(layout, r):
    incoming, outgoing, cross_a_b = [0, 0], [0, 0], [0, 0]
    relays, total_edges = 0, 0
    for s in range(S):
        node = r*S + s
        left, right = (layout.path(node, t) for t in (0, 1))
        valid(left[0] == right[0] == 0 and left[-1] == right[-1] == node, "endpoints", node)
        valid({a//S for a in left[1:-1]}.isdisjoint(b//S for b in right[1:-1]),
              "shared transit region", node)
        fan = []
        for t, chain in enumerate((left, right)):
            depth = len(chain)-1
            valid(depth <= 10 and layout.depth(node, t) == depth, "depth", node, t)
            kids = layout.children(node, t)
            valid(len(kids) == len(set(kids)) == (0 if depth == 10 else 9 if node == 0 else 10),
                  "fanout", node, t)
            fan.append(len(kids))
            total_edges += len(kids)
            external = 0
            for child in kids:
                valid(layout.parent(child, t) == node and layout.depth(child, t) == depth+1,
                      "wrong reverse edge", node, child, t)
                external += child // S != r
            cross_a_b[t] += external
            # Dual uses both trees every step. For alternating generations,
            # each sender forwards a generation whose parity is step-depth.
            leaving = (0, 1) if layout.dual else ((depth+t) % 2,)
            for step in leaving:
                outgoing[step] += external
                if depth and chain[-2]//S != r:
                    incoming[1-step] += 1
        if layout.dual:
            valid(node == 0 or min(fan) == 0, "simultaneous relay in two trees", node)
        else:
            valid(len(left) == len(right), "unequal depth", node)
        relays += int(any(fan))
    valid(relays == (2000 - (r == 0) if layout.dual else 1000), "relay count", r)
    valid(total_edges == 2*(S-(r == 0)), "edge count", r)
    valid(incoming == outgoing, "directions disagree", r, incoming, outgoing)
    if r < 100_000:
        expected = [5005 - (r == 0)]*2
    else:
        expected = [5001, 5000] if (r//10) % 2 == 0 else [5000, 5001]
    if layout.dual:
        expected = [sum(expected)]*2
    valid(outgoing == expected, "peak", r, outgoing, expected)
    return relays, total_edges, outgoing, cross_a_b


def lower(mode):
    layout = Layout(mode)
    total = Counter()
    for r, weight in classes():
        relays, edges, peaks, lanes = region(layout, r)
        total.update(regions=weight, relays=relays*weight, edges=edges*weight,
                     even=peaks[0]*weight, odd=peaks[1]*weight,
                     A=lanes[0]*weight, B=lanes[1]*weight)
    valid(total["regions"] == 1_000_000 and total["edges"] == 19_999_999_998, "totals", mode)
    valid(total["relays"] == (1_999_999_999 if layout.dual else 1_000_000_000), "relay total")
    valid(total["even"] == total["odd"] == 5_000_949_999*(1 + int(layout.dual)), "slot totals")
    valid(total["A"] == total["B"] == 5_000_949_999, "tree totals")
    print(mode, "500000 individual slots checked, weighted counts", dict(total), flush=True)


if __name__ == "__main__":
    upper()
    for name in ("alternate", "dual"):
        lower(name)
