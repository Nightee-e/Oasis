"""Compare freshness and ACK latency with all 60 planned generations charged."""
import argparse
import csv
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_timeline import events, load, quantile, require, ROLES


def compare(reports, drift_ns=0):
    """Only within-block receipt gaps. Retain unsent generations in the denominator."""
    require(all(r["mode"] == "pressure" for r in reports), "need pressure plan")
    samples = list(events(reports, drift_ns))
    sides = {r["role"]: r for r in reports}
    roles = ROLES[reports[0]["scope"]]
    for side, role in enumerate(roles):
        sender = sides[role]["timeline"]
        peer = sides[roles[1-side]]["timeline"]
        latest = -1
        advances = {}
        for seq, at, *_ in sorted(peer["reads"], key=lambda row: row[1]):
            if seq > latest:
                latest = seq
                advances[seq] = at
        for j, hz in enumerate(("full1", "cap3", "full2")):
            block = [r for r in samples if r["sender"] == role and r["hz"] == hz]
            start = 60*j
            ages = [advances[i] for i in range(start, start+60) if i in advances]
            gaps = [b-a for a, b in zip(ages, ages[1:])]
            rtt = [r["rtt_ns"] for r in block if r["rtt_ns"] is not None]
            ack50 = sum(r["slot_ns"] is not None and r["slot_ns"] <= 50_000_000
                        for r in block)
            sends = sender["sends"]
            active = [1+sum(i < seq and (ack is None or ack > sent)
                            for i, _, _, _, ack in sends)
                      for seq, _, sent, _, _ in sends if start <= seq < start+60]
            yield dict(sender=role, phase=hz, planned=60, submitted=len(block),
                       skipped=60-len(block), max_outstanding=max(active, default=0),
                       received=sum(r["received"] for r in block), advanced=len(ages),
                       ack=len(rtt), ack50=ack50, rtt_p50_us=quantile(rtt, 50),
                       rtt_p95_us=quantile(rtt, 95), gap_p95_us=quantile(gaps, 95),
                       gap_max_us=quantile(gaps, 100),
                       over_500ms_at_least=sum(r["out_lo_ns"] is not None and
                                               r["out_lo_ns"] > 500_000_000 for r in block))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+")
    parser.add_argument("--drift-ns", type=int, default=0)
    args = parser.parse_args()
    rows = list(compare(load(args.files), args.drift_ns))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
