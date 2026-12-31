"""Project both the data and return packets onto their physical directions."""
import argparse
import csv
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_timeline import events, load, require, ROLES


def rank(values, pct):
    if not values:
        return None
    return sorted(values)[(len(values)*pct+99)//100-1]


def segments(reports, drift_ns=0):
    records = list(events(reports, drift_ns))
    roles = ROLES[records[0]["scope"]]
    for src in roles:
        for leg in ("out", "back"):
            packets = [r for r in records if (r["sender"] == src) == (leg == "out")]
            submitted = len(packets) if leg == "out" else sum(
                r["reply_submit_ns"] is not None for r in packets)
            low = [r[leg+"_lo_ns"] for r in packets if r[leg+"_lo_ns"] is not None]
            high = [r[leg+"_hi_ns"] for r in packets if r[leg+"_hi_ns"] is not None]
            require(len(high) in (0, len(low)), "partial offset interval")
            result = dict(sender=src, kind="pose" if leg=="out" else "receipt",
                          submitted=submitted, observed=len(low),
                          lower_over_50ms=sum(v>50_000_000 for v in low),
                          lower_over_500ms=sum(v>500_000_000 for v in low),
                          lower_over_1s=sum(v>1_000_000_000 for v in low))
            for pct in (50, 95, 100):
                result[f"p{pct}_lo_ns"] = rank(low, pct)
                result[f"p{pct}_hi_ns"] = rank(high, pct)
            yield result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+")
    parser.add_argument("--drift-ns", type=int, default=0)
    args = parser.parse_args()
    rows = list(segments(load(args.files), args.drift_ns))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
