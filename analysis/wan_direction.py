"""Bound receive-to-ACK variation from existing paired slow trials. No network I/O."""
import csv
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_comparison import load_pair, pair, require


def ack_variation_floor(phases, spread_us, early_us=0, drift_us=0):
    """Time from peer read to local ACK read, including both application waits.

    early_us bounds how early the sender can run. drift_us bounds relative
    clock offset change across observations, not the absolute clock offset.
    """
    require(all(type(v) is int and v >= 0 for v in (spread_us, early_us, drift_us)),
            "negative uncertainty")
    first = phases[0]
    # Nearest-rank p95 is an upper bound on every launch delay for n=8 only.
    require(first["hz"] == "2a" and first["sent"] == first["ack"] == 8,
            "need all eight reference launches and acknowledgements")
    reference = first["rtt_us"][0] + first["launch_p95_us"]
    maximum = max(row["rtt_us"][2] for row in phases if row["ack"])
    return max(0, maximum-1-reference-spread_us-early_us-drift_us)


def rows():
    for name in ("slow", "aps1"):
        reports = load_pair(HERE, name)
        pair(list(reports.values()))
        for src, dst in (("mac", "win"), ("win", "mac")):
            phases = reports[src]["phases"]
            fresh = reports[dst]["freshness"]
            require(fresh["advanced"] == sum(p["sent"] for p in phases) == 76 and
                    sum(p["ack"] for p in phases) == 76, "need complete, ordered samples")
            spread = fresh["delay_range_us"]
            yield dict(trial=name, pose_sender=src, pose_reader=dst,
                       scheduled_to_read_range_us=spread,
                       ack_leg_floor_us_at_zero_uncertainty=ack_variation_floor(phases, spread))


if __name__ == "__main__":
    result = list(rows())
    writer = csv.DictWriter(sys.stdout, fieldnames=list(result[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(result)
