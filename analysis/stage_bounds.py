"""Exact marginal bounds for matched mandatory actions, separate from net throughput."""
from pathlib import Path
import csv
import sys

import progress_pairs as p

STAGES = {
    "entry": ("absent", "late_input"),
    "missed_gate": ("missed_gate",),
    "skipped": ("skipped",),
    "failed": ("failed",),
    "lost": ("lost",),
    "late": ("late",),
}
HEADER = ("file stage old_misses new_misses gain_min gain_max drop_min drop_max "
          "net_min net_max").split()


def limits(pool, stage, changed):
    """Count a subset of changed IDs with known size inside a larger set."""
    p.check(0 <= changed <= pool and 0 <= stage <= pool, "invalid marginal")
    return max(0, changed - (pool - stage)), min(changed, stage)


def compare(pair):
    a, b = pair[0], pair[1]
    p.check(a["required"] == b["required"], "different required sets")
    old, new = (x["required"] - x["main8"] for x in (a, b))
    gain, drop = b["gain8"], b["drop8"]
    p.check(old - gain == new - drop, "unmatched identities")
    total_a = total_b = 0
    for stage, keys in STAGES.items():
        u, v = (sum(x[k] for k in keys) for x in (a, b))
        total_a += u
        total_b += v
        gl, gh = limits(old, u, gain)
        dl, dh = limits(new, v, drop)
        yield stage, (u, v, gl, gh, dl, dh, gl - dh, gh - dl)
    p.check((total_a, total_b) == (old, new), "stage accounting")
    yield "all", (old, new, gain, gain, drop, drop, gain - drop, gain - drop)


def summary(path):
    # Intersect the limits separately within each pair, then add the counts.
    # Pooling trials first would allow an impossible match across different runs.
    pairs = p.audit(p.read(path))
    totals = {}
    for pair in pairs.values():
        for stage, values in compare(pair):
            prior = totals.setdefault(stage, [0] * len(values))
            totals[stage] = [x + y for x, y in zip(prior, values)]
    for stage, values in totals.items():
        yield path.name, stage, *values


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("stage_bounds.py FILE ...")
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(HEADER)
    for path in map(Path, sys.argv[1:]):
        out.writerows(summary(path))
