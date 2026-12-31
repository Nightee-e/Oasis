"""Offline regression tests for path counters, reversed roles and deadline counts."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_routes import by_machine, counters, report
from wan_timeline import load


class Routes(unittest.TestCase):
    def test_reversed(self):
        records = by_machine(HERE, "time3")
        for item, name, wire in zip(records, ("mac", "windows"), ("win", "mac")):
            original, = load([HERE / f"wan-time3-{name}.jsonl"])
            self.assertEqual(original["role"], wire)
            self.assertEqual(item["timeline"], original["timeline"])
            self.assertNotEqual(item["role"], wire)

    def test_pair_summary(self):
        rows = list(report(HERE, [f"time{i}" for i in range(1, 6)], 10_000_000))
        self.assertEqual(len(rows), 10)
        totals = {key: sum(r[key] for r in rows)
                  for key in ("planned", "sent", "seen", "ack", "ack50", "ip", "relay")}
        self.assertEqual(totals, dict(planned=968, sent=873, seen=873, ack=873,
                                      ack50=0, ip=0, relay=873))
        self.assertNotIn("paths", rows[0])
        self.assertEqual([row["transport_p50_ms"] for row in rows[-2:]], [722, 649])
        self.assertEqual([row["app_p50_us"] for row in rows[-2:]], [810845, 794986])

    def test_path_local_counters(self):
        a, b, c = [0, 15, 3, 1, 12000], [1, 7, 0, 0, 9000], [0, 13, 5, 4, 11000]
        data = dict(sends=[[0, 0, 1, 2, 9], [1, 3, 4, 5, 7], [2, 6, 8, 9, None]],
                    metrics=[[1, b, a], [0, a, c], [2, None, None]])
        self.assertEqual(counters(data), dict(paths=2, samples=2, transport_p50_ms=7,
                         transport_p95_ms=15, lost_delta=2, congestion_delta=3, min_cwnd=9000))
        c[2] = 2
        with self.assertRaises(ValueError):
            counters(data)
        data["metrics"].pop()
        with self.assertRaises(ValueError):
            counters(data)


if __name__ == "__main__":
    unittest.main()
