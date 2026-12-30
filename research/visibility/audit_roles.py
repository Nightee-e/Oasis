"""Independent offline audit of the nine runs that retained per-window masks.

The all-pairs loop is deliberately confined to this 100-device fixture.
No credentials, traffic, external packages or runtime modifications.
"""

import json
from collections import Counter
from itertools import groupby
from pathlib import Path
from typing import NamedTuple

N, W, GROUPS = 100, 12, 10
SOURCE = Path(__file__).resolve().parents[2] / "analysis" / "role-observations.jsonl"


def population(x):
    # int.bit_count is unavailable on Python 3.9.
    return bin(x).count("1")


def longest_absence(times):
    return max(map(len, format(times, "012b").split("1")))


def history(windows):
    """Transpose one 100-bit membership vector per window to one time mask per ID."""
    return [sum(((row >> i) & 1) << t for t, row in enumerate(windows))
            for i in range(N)]


class Result(NamedTuple):
    minimum: int
    never: int
    gap: int
    group_up: tuple
    group_down: tuple
    worst_contribution: int
    worst_reception: int
    pose_fail_relay: int
    pose_fail_leaf: int
    covered: int


def audit(row):
    if not __debug__:
        raise RuntimeError("Run without -O; input checks require assertions")
    assert row["friends"] == 4 and row["period_ms"] == 40
    assert row["boost_leaves"] == (row["case"] == "k")
    assert row["case"] in ("b", "j", "k")
    assert (row["Bps"], row["relay_Bps"]) == (
        (32768, 32768) if row["case"] == "b" else (28672, 69632))
    assert 90 * row["Bps"] + 10 * row["relay_Bps"] == 3200 * 1024
    masks = row["masks"]
    assert len(masks) == len(row["windows_m_c_truth_seen"]) == W
    assert all(len(pair) == 2 for pair in masks)
    voters, readers = zip(*((int(a, 16), int(b, 16)) for a, b in masks))
    distinct = inclusive = 0
    for t, (m, _, _, r) in enumerate(row["windows_m_c_truth_seen"]):
        a, b = voters[t], readers[t]
        assert 0 <= a < 1 << N and 0 <= b < 1 << N
        assert (population(a), population(b)) == (m, r)
        inclusive += m * r
        distinct += m * r - population(a & b)
    assert not voters[2] & (1 << 99)
    assert not voters[3] & sum(1 << i for i in range(9, N, GROUPS))
    left, right = history(voters), history(readers)
    outgoing = [0] * N
    incoming = [0] * N
    coverage = Counter()
    gap = 0
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            joint = a & b
            count = population(joint)
            outgoing[i] += count
            incoming[j] += count
            if i != j:
                coverage[count] += 1
                gap = max(gap, longest_absence(joint))
    assert sum(outgoing) == sum(incoming) == inclusive
    assert sum(coverage.values()) == N * (N - 1)
    assert sum(t * count for t, count in coverage.items()) == distinct

    def group_gaps(frames):
        # A group misses a window only if none of its ten members appear.
        return tuple(longest_absence(sum(bool(frame & mask) << t
                                         for t, frame in enumerate(frames)))
                     for mask in (sum(1 << i for i in range(g, N, GROUPS))
                                  for g in range(GROUPS)))

    observations = row["observations_frames_fresh_us_p95_us"]
    assert len(observations) == N
    failed = [fresh < 4_750_000 for _, fresh, _ in observations]
    return Result(min(coverage), coverage[0], gap, group_gaps(voters), group_gaps(readers),
                  min(outgoing), min(incoming), sum(failed[:10]), sum(failed[10:]), inclusive)


def report():
    rows = [json.loads(line) for line in SOURCE.read_text(encoding="utf-8").splitlines()]
    key = lambda row: (row["case"], row["trial"])
    rows.sort(key=key)
    assert list(map(key, rows)) == [(k, t) for k in "bjk" for t in (1, 2, 3)]
    print("case trial min_pair_windows zero_pairs max_pair_gap group_up_gap_by_id "
          "group_down_gap_by_id min_C_pct min_R_pct relay_pose_fails leaf_pose_fails")
    for case, trials in groupby(rows, key=lambda row: row["case"]):
        total = 0
        for row in trials:
            result = audit(row)
            total += result.covered
            print(case, row["trial"], result.minimum, result.never, result.gap,
                  result.group_up, result.group_down,
                  round(result.worst_contribution / 12, 3),
                  round(result.worst_reception / 12, 3),
                  result.pose_fail_relay, result.pose_fail_leaf)
        print(case, "pooled inclusive %", round(100 * total / (3 * W * N**2), 3))


if __name__ == "__main__":
    report()
