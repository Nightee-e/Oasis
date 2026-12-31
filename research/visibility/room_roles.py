"""Regional assignment of mutually exclusive volunteer roles after self-use.

Pool counts are conditional inputs, never inferred from device names or loopback rates.
Each domain has an independent quota in units of already provisioned role slots.
"""
from collections import Counter, defaultdict, deque
from itertools import combinations
from pathlib import Path
import csv
import json
import sys

LABELS = "ABIOG"
HEADER = ("profile layout region domains_out devices_out required worst_missing "
          "cut need eligible remaining").split()


def demand(source, layout):
    if layout not in ("split", "joint"):
        raise ValueError("layout")
    count = 999 if source else 1000
    roles = {"A": count, "B": count}
    roles.update({"I": 2, "O": 1} if layout == "split" else {"G": 1})
    return roles


def check_pools(pools, limit):
    total = 0
    for cap, groups in pools:
        if type(cap) is not int or cap < 0:
            raise ValueError("domain quota")
        for mask, n in groups.items():
            if (not mask or not set(mask) <= set(LABELS) or len(set(mask)) != len(mask)
                    or type(n) is not int or n < 0):
                raise ValueError("eligibility or count")
            total += n
    if total > limit:
        raise ValueError("more volunteers than available physical positions")


def minimum(counts, f, w):
    """Least supply after <=f domain losses and <=w individual withdrawals."""
    if type(f) is not int or type(w) is not int or min(f, w) < 0:
        raise ValueError("withdrawals")
    best = {(0, 0): 0}
    for cap, n in counts:
        after = {}
        for (lost, used), current in best.items():
            if lost < f:
                key = (lost + 1, used)
                after[key] = min(after.get(key, current), current)
            for take in range(min(n, w - used) + 1):
                value = current + min(cap, n - take)
                key = (lost, used + take)
                after[key] = min(after.get(key, value), value)
        best = after
    return min(best.values())


def shortage(roles, pools, f=0, w=0):
    """Largest deficit. The adversary can target a different cut in each case."""
    scores = []
    for k in range(1, len(roles) + 1):
        for group in combinations(roles, k):
            needed = sum(roles[label] for label in group)
            counts = [(cap, sum(n for mask, n in groups.items()
                                 if not set(group).isdisjoint(mask))) for cap, groups in pools]
            nominal = sum(min(cap, n) for cap, n in counts)
            left = minimum(counts, f, w)
            scores.append((needed - left, "".join(group), needed, nominal, left))
    gap, *proof = max(scores)
    return (max(0, gap), *proof)


def allocate(roles, pools):
    """Independent nominal construction. One integral flow per eligibility class."""
    residual = defaultdict(dict)
    def add(x, y, c):
        residual[x][y] = c
        residual[y][x] = 0
    for role, count in roles.items():
        add("source", role, count)
    for i, (cap, groups) in enumerate(pools):
        add(i, "sink", cap)
        for mask, n in groups.items():
            add((i, mask), i, n)
            for role in roles:
                if role in mask:
                    add(role, (i, mask), n)
    while True:
        parent = {"source": None}
        queue = deque(parent)
        while queue and "sink" not in parent:
            x = queue.popleft()
            for y, c in residual[x].items():
                if c > 0 and y not in parent:
                    parent[y] = x
                    queue.append(y)
        if "sink" not in parent:
            break
        path = []
        y = "sink"
        while parent[y] is not None:
            path.append((parent[y], y))
            y = parent[y]
        step = min(residual[x][y] for x, y in path)
        for x, y in path:
            residual[x][y] -= step
            residual[y][x] += step
    assigns = []
    fill = Counter()
    for i, (cap, groups) in enumerate(pools):
        used = 0
        for mask, n in groups.items():
            amounts = {r: residual[i, mask][r] for r in roles if r in mask and residual[i, mask][r]}
            size = sum(amounts.values())
            if size > n:
                raise ValueError("duplicate volunteer")
            if size:
                assigns.append((i, mask, amounts))
            fill.update(amounts)
            used += size
        if used > cap:
            raise ValueError("shared quota")
    if any(fill[r] > roles[r] for r in roles):
        raise ValueError("over-assignment")
    return sum(roles.values()) - sum(fill.values()), assigns


def solve(pools, layout, source=False, f=0, w=0):
    if type(source) is not bool:
        raise ValueError("source")
    check_pools(pools, 10000 - int(source))
    roles = demand(source, layout)
    missing, assignments = allocate(roles, pools)
    if missing != shortage(roles, pools)[0]:
        raise ValueError("flow and cut disagree")
    gap, cut, need, eligible, remaining = shortage(roles, pools, f, w)
    return dict(required=sum(roles.values()), nominal_missing=missing, worst_missing=gap,
                cut=cut, need=need, eligible=eligible, remaining=remaining,
                nominal_assignment=assignments)


def example(name):
    if name not in ("spread", "concentrated", "capped", "overlap", "split_only"):
        raise ValueError("unknown profile")
    result = []
    for i in range(10):
        groups = {"A": 100, "B": 100, "AB": 26, "IOG": 1}
        if name == "concentrated":
            groups["IOG"] = 10 if i == 0 else 0
        elif name == "overlap":
            groups = {"AB": 199, "IOG": 28}
        elif name == "split_only":
            groups = {"A": 100, "B": 100, "AB": 26, "IO": 1}
        result.append((222 if name == "capped" else 225, groups))
    return result


def examples():
    for name in ("spread", "concentrated", "capped", "overlap", "split_only"):
        for layout in ("split", "joint"):
            for source in (False, True):
                for f, w in ((0, 0), (1, 2)):
                    r = solve(example(name), layout, source, f, w)
                    yield (name, layout, "source" if source else "ordinary", f, w,
                           *(r[k] for k in HEADER[5:]))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        out = csv.writer(sys.stdout, lineterminator="\n")
        out.writerow(HEADER)
        out.writerows(examples())
    elif len(sys.argv) == 2:
        data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        print(json.dumps(solve(**data), ensure_ascii=False, indent=2))
    else:
        raise SystemExit("room_roles.py [PROFILE.json]")
