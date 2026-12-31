"""Pair aggregate receipts from the iroh trial. No dependency on network libraries."""
import csv
import json
from pathlib import Path
import sys

PHASES = [("warm", 8), ("34", 34), ("45", 45), ("90", 90)]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def pair(rows):
    sides = {r["role"]: r for r in rows}
    require(len(rows) == 2 and set(sides) == {"mac", "win"}, "require both distinct peers")
    policy = rows[0].get("relay_policy", "default")
    require(policy in ("default", "aps1-1", "disabled") and
            all(r.get("relay_policy", "default") == policy for r in rows), "relay mismatch")
    slow = rows[0].get("mode") == "slow"
    phases = [("2a", 8), ("5", 20), ("10", 40), ("2b", 8)] if slow else PHASES
    if rows[0].get("mode") == "pressure":
        phases = [("full1", 60), ("cap3", 60), ("full2", 60)]
    out = []
    for role, other in (("mac", "win"), ("win", "mac")):
        r = sides[role]
        require(r["scope"] == "paired-iroh" and r["invalid"] == 0, "unpaired or invalid trial")
        require(r.get("mode") == rows[0].get("mode"), "different modes")
        require(len(r["phases"]) == len(phases), "phases")
        if slow:
            rec = r["freshness"]
            got = sum(p["received"] for p in r["phases"])
            require(rec["advanced"]+rec["obsolete"] == got, "refresh counts")
            require(0 <= rec["tail_missing"] <= 76-got, "tail count")
            if rec["advanced"] >= 2:
                require(0 <= rec["gap_p95_us"] <= rec["gap_max_us"], "gap")
        for i, (hz, planned) in enumerate(phases):
            p = r["phases"][i]
            received = sides[other]["phases"][i]["received"]
            require((p["hz"], p["planned"]) == (hz, planned), "wrong sequence")
            require(0 <= p["slot_ack_8ms"] <= p["slot_ack_50ms"] <= p["ack"] <=
                    received <= p["sent"] <= planned, "inconsistent accounting")
            for key, count in (("send_path", p["sent"]), ("ack_path", p["ack"])):
                require(set(p[key]) <= {"ip", "relay", "unknown"} and
                        all(type(n) is int and n >= 0 for n in p[key].values()) and
                        sum(p[key].values()) == count, "invalid path counts")
            median, p95, maximum = p["rtt_us"]
            if p["ack"]:
                require(0 <= median <= p95 <= maximum, "bad quantiles")
            else:
                require(p["rtt_us"] == [None]*3, "unexpected RTT")
            out.append(dict(sender=role, hz=hz, sent=p["sent"], received=received,
                            ack=p["ack"], ack8=p["slot_ack_8ms"], ack50=p["slot_ack_50ms"],
                            ip=p["send_path"].get("ip", 0), relay=p["send_path"].get("relay", 0),
                            unknown=p["send_path"].get("unknown", 0),
                            rtt_p50_us=median, rtt_p95_us=p95, rtt_max_us=maximum,
                            launch_p95_us=p["launch_p95_us"]))
    return out


if __name__ == "__main__":
    records = [json.loads(line) for line in Path(sys.argv[1]).read_text(encoding="utf-8-sig").splitlines()]
    data = pair(records)
    writer = csv.DictWriter(sys.stdout, fieldnames=list(data[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
