"""Pair handshake refusals/timeouts and idle observations separately from pose RTT."""
import csv
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_timeline import load, require
from wan_segments import rank


def pair(trial, reports):
    require(trial in ("time6", "time7", "time8", "time9"), "unsupported session")
    mac, win = reports
    run = mac["run"]
    require(run == win["run"] and len(run) == 16 and
            all(c in "0123456789abcdef" for c in run), "trial mismatch")
    # Old protocol roles denote dialer ('mac') and acceptor ('win').
    expected = ("win", "mac") if trial == "time7" else ("mac", "win")
    require((mac["role"], win["role"]) == expected, "wrong directions")
    for machine, r in zip(("mac", "windows"), reports):
        row = dict(trial=trial, machine=machine, dialer=int(r["role"]=="mac"))
        if trial in ("time6", "time7"):
            dial = r["role"] == "mac"
            require(r["scope"] == "paired-iroh" and r["completed"] is False and
                    r["stage"] == ("dial" if dial else "accept") and
                    r["error"] == "TimeoutError" and "phases" not in r and
                    ("dial_us" in r) == dial, "expected pre-payload timeout")
            yield dict(row, policy="disabled", stage=r["stage"], result=r["error"],
                       dial_us=r.get("dial_us"))
            continue
        policy = "default" if trial == "time8" else "aps1-1"
        require(r["scope"] == "paired-idle" and r["payloads"] == 0 and
                r.get("relay_policy", "default") == policy, "wrong idle session")
        ticks = r["selected_rtt_ms"]
        require(0 < len(ticks) <= 31 and ticks[-1][0] == r["duration_ms"] and
                all(a[0] <= b[0] for a, b in zip(ticks, ticks[1:])), "tick sequence")
        values = [v for _, v in ticks if v is not None]
        require(all(type(v) is int and v >= 0 for v in values), "invalid RTT")
        before, after = r["connected"], r["end"]
        selected = sorted({p[:-1] for _, paths in r["changes"] for p in paths
                           if p.endswith("*")})
        require(set(selected) <= {"ip", "relay", "other"}, "unexpected path")
        yield dict(row, policy=policy, stage="idle", result="closed" if r["closed"] else "open",
                   duration_ms=r["duration_ms"], selected="+".join(selected),
                   missed_events=r["events"].get("missed", 0),
                   first_attempts=before["holepunch_attempts"],
                   attempts=after["holepunch_attempts"], direct=after["num_conns_direct"],
                   ip_added=after["transport_ip_paths_added"],
                   limited=after["relay_conns_ratelimited"], drops=after["send_relay_queue_full"],
                   samples=len(values), min_ms=min(values, default=None),
                   p50_ms=rank(values, 50), max_ms=max(values, default=None))


def summary(trials):
    for name in trials:
        records = []
        for device in ("mac", "windows"):
            r, = load([HERE/f"wan-{name}-{device}.jsonl"])
            records.append(r)
        yield from pair(name, records)


if __name__ == "__main__":
    rows = list(summary(sys.argv[1:] or ["time6", "time7", "time8", "time9"]))
    keys = list(dict.fromkeys(k for row in rows for k in row))
    writer = csv.DictWriter(sys.stdout, fieldnames=keys, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
