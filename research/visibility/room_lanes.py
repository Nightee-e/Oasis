"""Necessary budget when a whole local ingress lane crosses the remote receive port."""
from pathlib import Path
from runpy import run_path
import csv
import sys

HERE = Path(__file__).resolve().parent
ingress = run_path(str(HERE / "ingress_order.py"))
N, GOAL = 1250, 79
REMOTE, LOCAL, PORT = 596, 412, 125_000_000
HEADER = ("mode traffic plan shared floor public_Bps local_if_full peak_groups "
          "min_full_bps").split()


def min_local(hits, need, n=90):
    if not (0 <= hits <= n and 0 <= need <= n):
        raise ValueError("counts")
    return max(0, need - (n - hits))


def budget(hits, z, high=GOAL, n=90):
    if not 0 <= z <= high <= n:
        raise ValueError("tiers")
    low = [min_local(v, z, n) for v in hits]
    price = sorted(min_local(v, high, n) - a for v, a in zip(hits, low))
    local = sum(low)
    for k in range(len(hits) + 1):
        remote = len(hits) * z + k * (high - z)
        yield local, remote * REMOTE + local * LOCAL
        if k < len(hits):
            local += price[k]


def schedule(root, gate):
    rows = ingress["packets"](root, gate)
    _, plan = ingress["solution"](ingress["order"](rows, "group"), ingress["CAP"])
    hits = [0] * N
    for i, (_, p) in enumerate(plan):
        hits[p.group] += i % 2
    if sum(hits) != 56250:
        raise ValueError("unequal lanes")
    return hits


def summarize(root):
    plans = {"parity": [90 * (g % 2) for g in range(N)]}
    for name in ("original", "early"):
        plans[name] = schedule(root, name)
    for name, assigned in plans.items():
        lanes = {"none": [0] * N, "lane0": [90 - x for x in assigned],
                 "lane1": assigned, "both": [90] * N}
        for shared, counts in lanes.items():
            for z in (0, 30, 45):
                costs = list(budget(counts, z))
                for mode, hz in (("T", 25), ("D", 40)):
                    for level, a, b in (("light", 4445, 5556), ("heavy", 5560, 4450)):
                        public = (a + b) * hz * 224 + 256 * a
                        maximum = max((k for k, (_, size) in enumerate(costs)
                                       if size + public <= PORT), default=-1)
                        local, total = costs[-1]
                        yield (mode, level, name, shared, z, public, local,
                               maximum, 8 * (total + public))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("room_lanes.py KEPT")
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(HEADER)
    output.writerows(summarize(Path(sys.argv[1])))
