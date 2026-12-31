"""Replay a silence deadline against the aggregate WAN records. No network I/O."""
import argparse
import csv
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_comparison import gap_excess_floor_us, load_pair, pair, require


def timeout_bounds(fresh, limit_us):
    """Only increasing pose sequences renew the timer. At a tie, renew first."""
    require(type(limit_us) is int and limit_us >= 0, "deadline in whole microseconds")
    count = fresh["advanced"] - 1
    require(count >= 1, "no completed interval")
    minimum = gap_excess_floor_us(fresh, limit_us)
    high = fresh["gap_max_us"]
    p95 = fresh["gap_p95_us"]
    # ceil(gap in microseconds) > integer deadline iff gap > deadline.
    n = int(high > limit_us)
    if p95 > limit_us:
        n += count // 20
    return dict(timeout_us=limit_us, gaps_over_min=n,
                longest_hidden_floor_us=max(0, high - 1 - limit_us),
                total_hidden_floor_us=minimum,
                no_hide_timeout_us=high,
                extra_exit_wait_us=max(0, high - limit_us))


def replay(limit_us):
    for name in ("slow", "aps1"):
        reports = load_pair(HERE, name)
        pair(list(reports.values()))
        for sender, recipient in (("mac", "win"), ("win", "mac")):
            bounds = timeout_bounds(reports[recipient]["freshness"], limit_us)
            yield dict(trial=name, sender=sender, recipient=recipient, **bounds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout-us", type=int, default=1_000_000)
    args = parser.parse_args()
    if args.timeout_us < 0:
        parser.error("expected a nonnegative timeout")
    rows = list(replay(args.timeout_us))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
