"""Verify bounds using offset clocks and missing replies. No sockets."""
import csv
from pathlib import Path
import random
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_check import PHASES
from wan_timeline import events, interval, load, quantile, summarize
from wan_segments import segments


def make_pair(seed, missing=False):
    rng = random.Random(seed)
    tags = [hz for hz, n in PHASES for _ in range(n)]
    reports, exact = [], {}
    offset = rng.randrange(-10**12, 10**12)
    for side, role in enumerate(("mac", "win")):
        sends, reads = [], []
        for i in range(len(tags)):
            due = i*100_000_000
            start = due + rng.randrange(200_000)
            forward, back = (rng.randrange(40_000, 9_000_000) for _ in range(2))
            handling = rng.randrange(30_000)
            bias = offset if side == 0 else -offset
            arrival = start+forward+bias
            reply = arrival+handling
            ack = reply+back-bias
            sends.append([i, due, start, start+1000, None if missing and i < 2 else ack])
            if not (missing and i == 0):
                reads.append([i, arrival, reply, reply+1000])
            exact[role, i] = (forward, back, handling)
        phases = []
        for phase, count in PHASES:
            block = [s for s in sends if tags[s[0]] == phase]
            done = [s for s in block if s[-1] is not None]
            rtt = [s[-1]-s[2] for s in done]
            phases.append(dict(hz=phase, planned=count, sent=count, ack=len(done),
                               received=sum(tags[r[0]] == phase for r in reads),
                               slot_ack_8ms=sum(s[-1]-s[1] <= 8_000_000 for s in done),
                               slot_ack_50ms=len(done),
                               send_path={"relay": count}, ack_path={"relay": len(done)},
                               rtt_us=[quantile(rtt, n) for n in (50, 95, 100)],
                               launch_p95_us=quantile([s[2]-s[1] for s in block], 95)))
        reports.append(dict(role=role, phases=phases, invalid=0, scope="paired-iroh",
                            timeline=dict(version=1, run="0000000000000abc", sends=sends,
                                          reads=reads)))
    t, u = (report["timeline"] for report in reports)
    t["reads"], u["reads"] = u["reads"], t["reads"]
    return reports, exact


class Timeline(unittest.TestCase):
    def test_exact(self):
        for seed in range(16):
            reports, exact = make_pair(seed)
            data = list(events(reports[::-1]))
            self.assertEqual(len(data), 354)
            for r in data:
                out, back, handle = exact[r["sender"], r["seq"]]
                self.assertEqual(r["handle_ns"], handle)
                self.assertEqual(r["slot_ns"], out+back+handle+r["launch_ns"])
                for prefix, true in (("out", out), ("back", back)):
                    self.assertLessEqual(r[prefix+"_lo_ns"], true)
                    self.assertGreaterEqual(r[prefix+"_hi_ns"], true)

    def test_missing(self):
        reports, _ = make_pair(1, True)
        samples = list(events(reports))
        self.assertIsNone(samples[0]["out_lo_ns"])
        self.assertIsNotNone(samples[1]["out_lo_ns"])
        self.assertIsNone(samples[1]["back_hi_ns"])
        row = next(summarize(samples))
        self.assertEqual((row["no_read"], row["no_ack"]), (1, 1))

    def test_uncertainty(self):
        self.assertEqual(interval(17, -10, 3), (7, 20))
        self.assertEqual(interval(17, None, 3), (None, 20))
        self.assertEqual(interval(None, None, 0), (None, None))
        self.assertEqual(interval(10, -15, 5), (10, 15))
        with self.assertRaises(ValueError):
            interval(10, -15, 4)

    def test_physical_direction_and_missing(self):
        reports, exact = make_pair(11, True)
        # Both a pose from A and an ACK from A are A -> B traffic.
        for row in segments(reports, drift_ns=5000):
            a = row["sender"]
            if row["kind"] == "pose":
                sample = [exact[a, i][0] for i in range(1, 177)]
                self.assertEqual(row["submitted"], 177)
            else:
                b = "win" if a == "mac" else "mac"
                sample = [exact[b, i][1] for i in range(2, 177)]
                self.assertEqual(row["submitted"], 176)
            self.assertEqual(row["observed"], len(sample))
            for pct in (50, 95, 100):
                true = sorted(sample)[(len(sample)*pct+99)//100 - 1]
                self.assertLessEqual(row[f"p{pct}_lo_ns"], true)
                self.assertGreaterEqual(row[f"p{pct}_hi_ns"], true)

    def test_detect_mixed_hints_or_paths(self):
        reports, _ = make_pair(12)
        reports[0]["initial_hint"] = "one-public-socket"
        with self.assertRaises(ValueError):
            list(events(reports))
        reports[1]["initial_hint"] = "one-public-socket"
        reports[0]["timeline"]["paths"] = [[i, "relay", "relay"] for i in range(177)]
        self.assertEqual(len(list(events(reports))), 354)
        reports[0]["timeline"]["paths"][3][1] = "ip"
        with self.assertRaises(ValueError):
            list(events(reports))

    def test_reject(self):
        for change in ("run", "repeat", "scope", "chronology", "bad_time"):
            reports, _ = make_pair(2)
            t = reports[0]["timeline"]
            if change == "run":
                t["run"] = "0"*16
            if change == "repeat":
                t["reads"].append(t["reads"][0])
            if change == "scope":
                reports[0]["scope"] = "loop"
            if change == "chronology":
                t["reads"][0][2] = t["reads"][0][1]-1
            if change == "bad_time":
                t["sends"][0][-1] += 10**9
            with self.assertRaises(ValueError):
                list(events(reports))

    def test_real_local_pair(self):
        data = list(events(load([HERE / "wan-timeline-slow-mac.jsonl"])))
        self.assertEqual(len(data), 152)
        self.assertEqual(max(r["out_hi_ns"]-r["out_lo_ns"] for r in data), 227209)
        with (HERE / "wan-timeline-mac.csv").open(encoding="ascii", newline="") as f:
            archived = list(csv.DictReader(f))
        self.assertEqual([{k: str(v) for k, v in row.items()} for row in summarize(data)],
                         archived[8:16])


if __name__ == "__main__":
    unittest.main()
