"""Match the two independent receipt records. No common clock is assumed."""
import csv
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_check import pair, require

TRIALS = ("pose", "slow", "aps1")


def load_pair(folder, name):
    reports = {}
    for role in ("mac", "win"):
        suffix = "windows" if role == "win" else "mac"
        path = folder/f"wan-{name}-{suffix}.jsonl"
        r = json.loads(path.read_text(encoding="utf-8-sig"))
        require(r["role"] == role, "file label")
        require(r.get("relay_policy", "default") ==
                ("aps1-1" if name == "aps1" else "default"), "route label")
        require((r.get("mode") == "slow") == (name != "pose"), "rate label")
        reports[role] = r
    return reports


def comparison(folder):
    for name in TRIALS:
        reports = load_pair(folder, name)
        joined = pair(list(reports.values()))
        for sender, recipient in (("mac", "win"), ("win", "mac")):
            src = [entry for entry in joined if entry["sender"] == sender]
            fresh = reports[recipient].get("freshness", {})
            n = {k: sum(row[k] for row in src) for k in
                 ("sent", "received", "ack", "ack8", "ack50", "relay", "ip", "unknown")}
            yield dict(trial=name, sender=sender, recipient=recipient, **n,
                       not_seen=n["sent"]-n["received"], seen_not_acked=n["received"]-n["ack"],
                       receive_gap_max_us=fresh.get("gap_max_us"),
                       receive_gap_p95_us=fresh.get("gap_p95_us"),
                       receiver_delay_range_us=fresh.get("delay_range_us"))


if __name__ == "__main__":
    rows = list(comparison(Path(sys.argv[1]) if len(sys.argv)>1 else HERE))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
