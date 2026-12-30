"""Exact integer allocation for the conditional four-role cost model in share-budget.md."""
from fractions import Fraction as F
from itertools import product
import json
from math import ceil, floor
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "analysis"
MINIMUM, TOTAL = 28, 144
FIXED = {"V": (28, 28, 28, 60), "A": (60, 28, 28, 28), "L": (28, 44, 44, 28),
         "B": (36,) * 4, "F": (37, 38, 37, 32), "W": (35, 37, 39, 33)}


def read(file, case, rate):
    lines = (DATA / (file + "-observations.jsonl")).read_text(encoding="utf-8").splitlines()
    selected = sorted((r for r in map(json.loads, lines) if r["case"] == case),
                      key=lambda r: r["trial"])
    if [r["trial"] for r in selected] != [1, 2, 3, 4]:
        raise ValueError("expected four separate trials")
    for r in selected:
        if (r["stage_rate"], r["Bps"], len(r["stage_path_ns"])) != (rate, 28672, 160 if rate else 0):
            raise ValueError("unexpected load")
    return selected


def counts(row):
    paths = row["stage_path_ns"]
    issued = [p for pair in paths for p in pair if p is not None]
    if len(issued) != 200 or any(len(p) != 6 for p in issued):
        raise ValueError("expected 200 planned paths")
    calls = sum(p[0] is not None for p in issued)
    relays = tuple(sum(pair[k] is not None and pair[k][2] is not None for pair in paths)
                   for k in (0, 1))
    reads = sum(p[3] is not None for p in issued)
    return (calls, *relays, reads)


def charges(row):
    return tuple(end[1] - start[1] for start, end in zip(row["stage_meter"][0], row["stage_meter"][8]))


def fit(no_stage, stage):
    def means(rows, function):
        return tuple(F(sum(col), len(rows)) for col in zip(*map(function, rows)))

    base, active, executed = means(no_stage, charges), means(stage, charges), means(stage, counts)
    if len(base) != 4 or len(active) != 4:
        raise ValueError("expected four roles")
    model = []
    for n, x, c, divisor in zip(base, active, executed, (1, 2, 2, 1)):
        if x <= n or c <= 0:
            raise ValueError("positive slope and count required")
        model.append((n / 4096, (x - n) / (1024 * divisor * c)))
    return tuple(model)


def scenarios():
    n, x = read("stage", "N", 0), read("admission", "X", 50)
    return {"pooled": [fit(n, x)],
            "same-index": [fit([a], [b]) for a, b in zip(n, x)],
            "all-pairs": [fit([a], [b]) for a, b in product(n, x)]}


def need(models, rate, strict=False):
    """Minimal per-role budgets at rate, or immediately to its right."""
    rounding = (lambda x: floor(x) + 1) if strict else ceil
    return tuple(max(MINIMUM, rounding(max(b + rate * k for b, k in column)))
                 for column in zip(*models))


def max_rate(models):
    """Tabulate per-role worst-case breakpoints, then search the sorted union."""
    upper = TOTAL - 3 * MINIMUM
    points = sorted({min((budget - b) / k for b, k in column)
                     for column in zip(*models) for budget in range(MINIMUM, upper + 1)})
    if not points or sum(need(models, F(0))) > TOTAL:
        raise ValueError("infeasible at zero, or empty input")
    lo, hi = 0, len(points)
    while lo < hi:
        mid = (lo + hi) // 2
        if sum(need(models, points[mid])) <= TOTAL:
            lo = mid + 1
        else:
            hi = mid
    optimum = points[lo - 1]
    return optimum, need(models, optimum), need(models, optimum, strict=True)


def score(model, budget):
    return min((amount - b) / k for amount, (b, k) in zip(budget, model))


def main():
    groups = scenarios()
    for name, models in groups.items():
        optimum, required, more = max_rate(models)
        print(name, f"{float(optimum):.6f}", required, "strictly higher needs", more)
        for q in (50, 80):
            allocation = need(models, q)
            print(q, allocation, sum(allocation))
    full = groups["all-pairs"]
    for name, budget in FIXED.items():
        scores = [score(m, budget) for m in full]
        print(name, budget, "pooled/min/max", *(f"{float(x):.6f}" for x in
              (score(groups["pooled"][0], budget), min(scores), max(scores))),
              "at least 50", sum(x >= 50 for x in scores))
    uplift = [score(m, FIXED["F"]) - score(m, FIXED["B"]) for m in full]
    print("F minus B", float(min(uplift)), float(max(uplift)))
    for index, model in enumerate(full):
        bound = (TOTAL - sum(b for b, _ in model)) / sum(k for _, k in model)
        print(f"N{1 + index // 4} X{1 + index % 4}", f"continuous <= {float(bound):.6f}",
              "integer", f"{float(max_rate([model])[0]):.6f}",
              "cost at 50, 80", *(sum(need([model], q)) for q in (50, 80)))


if __name__ == "__main__":
    main()
