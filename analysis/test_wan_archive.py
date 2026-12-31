"""Recheck the published WAN observations without opening a network socket."""
import csv
import itertools
import json
from pathlib import Path
import statistics
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_comparison import comparison, gap_excess_floor_us, load_pair, pair
from portal_timeout import replay, timeout_bounds


class Archive(unittest.TestCase):
    def test_windows_timing(self):
        with (HERE / "wan-timing-windows.csv").open(encoding="ascii", newline="") as f:
            records = list(csv.DictReader(f))
        self.assertEqual(len(records), 48)
        for name, timely in (("loop", 263), ("worker", 506), ("repeat", 263)):
            rows = [r for r in records if r["run"] == name]
            self.assertEqual(sum(int(r["ack8"]) for r in rows), timely)
            for role in ("client", "server"):
                for mode in ("fast", "slow"):
                    phases = [r for r in rows if r["role"] == role and r["mode"] == mode]
                    planned = [8, 34, 45, 90] if mode == "fast" else [8, 20, 40, 8]
                    for key in ("sent", "received", "ack", "ack50"):
                        self.assertEqual([int(r[key]) for r in phases], planned)

    def test_echo(self):
        data = json.loads((HERE / "wan-echo-mac.json").read_text(encoding="utf-8"))
        self.assertEqual(data["scope"], "paired-iroh-echo")
        records = data["datagrams"]
        self.assertEqual([r[0] for r in records], list(range(10)))
        self.assertTrue(all(a == b == "relay" for _, a, b, _ in records))
        self.assertEqual(statistics.median(r[-1] for r in records), 584026.5)

    def test_published_table(self):
        rows = list(comparison(HERE))
        self.assertEqual(len(rows), 6)
        with (HERE / "wan-comparison.csv").open(encoding="utf-8", newline="") as f:
            expected = list(csv.DictReader(f))
        self.assertEqual([{k: "" if v is None else str(v) for k, v in row.items()}
                          for row in rows], expected)
        keys = ("sent", "received", "ack", "not_seen", "seen_not_acked",
                "relay", "ip", "unknown", "ack8", "ack50")
        self.assertEqual([sum(row[k] for row in rows) for k in keys],
                         [658, 629, 522, 29, 107, 658, 0, 0, 0, 0])
        self.assertEqual([row["no_refresh_over_500ms_floor_us"] for row in rows],
                         [None, None, 32398, 2727534, 1672671, 2063498])

    def test_direction(self):
        fast = list(load_pair(HERE, "pose").values())
        phases = pair(fast[::-1])
        self.assertEqual([(p["sender"], p["hz"], p["sent"] - p["received"])
                          for p in phases if p["sent"] != p["received"]],
                         [("win", "90", 29)])
        for trial in ("slow", "aps1"):
            records = load_pair(HERE, trial)
            for record in records.values():
                self.assertEqual(record["freshness"]["advanced"], 76)
                self.assertEqual(record["duplicates"], 0)
                self.assertTrue(all(p["ack_path"] == {"relay": p["planned"]}
                                    for p in record["phases"]))

    def test_reject_bad_pairs(self):
        mac, win = load_pair(HERE, "slow").values()
        wrong_relay = load_pair(HERE, "aps1")["win"]
        for other in (mac, wrong_relay, dict(win, scope="mac-loopback"),
                      dict(win, phases=list(reversed(win["phases"])))):
            with self.assertRaises(ValueError):
                pair([mac, other])

    def test_duration_floor(self):
        self.assertIsNone(gap_excess_floor_us({}, 500_000))
        self.assertEqual(gap_excess_floor_us({"advanced": 1}, 500_000), 0)
        # Resolve p95 independently with integral nanosecond gaps near a threshold.
        for n, long_count in itertools.product((1, 19, 20, 21, 40, 75), range(6)):
            if long_count > n:
                continue
            gaps = [499_999_999] * (n - long_count) + [525_000_001] * long_count
            gaps[-1] += 50_000_000
            q95 = gaps[-1 - n // 20]
            stats = dict(advanced=n+1, gap_max_us=(gaps[-1]+999)//1000,
                         gap_p95_us=(q95+999)//1000)
            bound = gap_excess_floor_us(stats, 500_000)
            self.assertLessEqual(bound * 1000, sum(max(0, g-500_000_000) for g in gaps))
            self.assertGreater(bound, 0)
            self.assertEqual(gap_excess_floor_us(stats, 600_000), 0)

    def test_visibility_limit(self):
        rows = list(replay(1_000_000))
        self.assertEqual([r["gaps_over_min"] for r in rows], [0, 4, 1, 1])
        self.assertEqual([r["total_hidden_floor_us"] for r in rows],
                         [0, 727534, 281905, 366705])
        for row in rows:
            rec = load_pair(HERE, row["trial"])[row["recipient"]]["freshness"]
            limit = row["no_hide_timeout_us"]
            self.assertEqual(timeout_bounds(rec, limit)["gaps_over_min"], 0)
            self.assertGreater(timeout_bounds(rec, limit-1)["gaps_over_min"], 0)
        with self.assertRaises(ValueError):
            timeout_bounds({"advanced": 1}, 1_000_000)


if __name__ == "__main__":
    unittest.main()
