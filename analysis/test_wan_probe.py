"""Run with the same dependencies as wan_probe.py. No socket opened here."""
from pathlib import Path
import sys
import tempfile
import unittest
import io
from contextlib import redirect_stdout

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import wan_check as audit
try:
    import wan_probe as probe
except ModuleNotFoundError as error:
    if __name__ == "__main__" or error.name not in {"iroh", "nacl"}:
        raise
    raise unittest.SkipTest("install the dependencies from wan_probe.py for probe tests") from error


class Trial(unittest.TestCase):
    def test_socket_counter_selection(self):
        from types import SimpleNamespace
        stats = {"socket:num_conns_direct": SimpleNamespace(value=1, description="omitted"),
                 "socket:send_relay_queue_full": SimpleNamespace(value=0),
                 "socket:private_field": SimpleNamespace(value=1234)}
        row = probe.socket_counters(SimpleNamespace(stats=lambda: stats))
        self.assertEqual(row["num_conns_direct"], 1)
        self.assertEqual(row["send_relay_queue_full"], 0)
        self.assertIsNone(row["relay_conns_ratelimited"])
        self.assertNotIn("private_field", row)
        self.assertNotIn("omitted", str(row))

    def test_selected_metrics(self):
        from types import SimpleNamespace
        paths, ids = [], {}
        conn = SimpleNamespace(paths=lambda: paths)
        self.assertEqual(probe.selected(conn, ids), ("unknown", None))
        stats = SimpleNamespace(lost_packets=3, congestion_events=2, cwnd=12000)
        path = SimpleNamespace(is_selected=True, is_relay=True, is_ip=False, rtt_ms=43,
                               id="private-path", remote_addr="private-address", stats=stats)
        paths.append(path)
        self.assertEqual(probe.selected(conn, ids), ("relay", [0, 43, 3, 2, 12000]))
        self.assertEqual(probe.selected(conn, ids), ("relay", [0, 43, 3, 2, 12000]))
        path.id, path.is_ip, path.is_relay = "other", True, False
        self.assertEqual(probe.selected(conn, ids), ("ip", [1, 43, 3, 2, 12000]))
        paths.append(path)
        self.assertEqual(probe.selected(conn, ids), ("unknown", None))

    def test_in_flight(self):
        entries = probe.pressure_plan()
        self.assertEqual(len(entries), 180)
        self.assertEqual([entries[i] for i in (0, 60, 120)],
                         [("full1", 0), ("cap3", 9*probe.NS), ("full2", 18*probe.NS)])
        self.assertFalse(probe.skip_stale("full1", range(10), []))
        self.assertTrue(probe.skip_stale("cap3", range(10), range(7)))
        self.assertFalse(probe.skip_stale("cap3", range(10), range(8)))
        self.assertFalse(probe.skip_stale("full2", range(10), []))

    def test_pressure_replay(self):
        from wan_pressure import compare
        # A deterministic 550 ms RTT, with no packet loss. Both ends use
        # identical clocks and the same synthetic send/receive timeline.
        entries = probe.pressure_plan()
        sent, ack, seen, skips = {}, {}, {}, []
        trace = dict(version=1, run="11ee11ee11ee11ee", sends=[], reads=[], paths=[])
        for i, (phase, due) in enumerate(entries):
            finished = {k: v for k, v in ack.items() if v[0] <= due}
            if probe.skip_stale(phase, sent, finished):
                skips.append([i, due, due])
                continue
            received, done = due+275_000_000, due+550_000_000
            sent[i] = (due, due, "relay")
            ack[i] = (done, "relay")
            seen[i] = received
            trace["sends"].append([i, due, due, due+500, done])
            trace["reads"].append([i, received, received+1000, received+1500])
            trace["paths"].append([i, "relay", "relay"])
        reports = [dict(scope="paired-iroh", role=role, mode="pressure",
                        timeline=trace, skipped=skips,
                        **probe.summary(entries, sent, seen, ack, 0, 0))
                   for role in ("mac", "win")]
        rows = list(compare(reports))
        for side in (rows[:3], rows[3:]):
            self.assertEqual([r["planned"] for r in side], [60]*3)
            self.assertEqual([r["submitted"] for r in side], [60, 30, 60])
            self.assertEqual([r["max_outstanding"] for r in side], [6, 3, 6])
            self.assertEqual([r["gap_max_us"] for r in side], [100000, 400000, 100000])
        skips.pop()
        with self.assertRaises(ValueError):
            list(compare(reports))

    def test_hint_filter(self):
        from types import SimpleNamespace
        # Parse strings only. No socket is created or contacted.
        for item in ("127.0.0.1:80", "10.1.2.3:443", "100.64.1.1:5555",
                     "[::1]:123", "[fe80::1%en0]:9000", "[ff02::1]:4040",
                     "[::ffff:10.0.0.1]:44", "192.0.2.4:99", "224.1.2.3:1",
                     "https://host", "peer:123", "8.8.8.8:99999", "8.8.8.8:0001",
                     None, {}, "8.8.8.8:1/anything"):
            self.assertFalse(probe.public_socket(item))
        hints = ["192.168.1.10:9999", "8.8.8.8:40000", "[2606:4700:4700::1111]:1234"]
        addr = SimpleNamespace(direct_addresses=lambda: hints)
        self.assertEqual(probe.endpoint_hint(addr), hints[1])
        self.assertTrue(probe.public_socket(hints[2]))
        del hints[1:]
        with self.assertRaises(ValueError):
            probe.endpoint_hint(addr)

    def test_samples_and_timing(self):
        for role in ("mac", "win"):
            self.assertEqual([len(x) for x in probe.samples(role)], [412]*3)
        for slow, count in [(False, 177), (True, 76)]:
            stamps = [ns for _, ns in probe.plan(slow)]
            self.assertEqual(len(stamps), count)
            self.assertEqual(stamps, sorted(set(stamps)))

    def test_newest_only(self):
        entries = probe.plan(True)
        events = {0: 90, 2: 1_100_000_090, 1: 1_100_000_130, 5: 2_700_000_090}
        stats = probe.freshness(entries, events)
        self.assertEqual(stats["advanced"], 3)
        self.assertEqual(stats["obsolete"], 1)
        self.assertEqual(stats["gap_max_us"], 1_600_000)
        self.assertEqual(stats["tail_missing"], 70)
        self.assertEqual(stats["delay_range_us"], 200_000)
        self.assertIsNone(probe.freshness(entries, {})["gap_max_us"])

    def test_identity(self):
        with tempfile.TemporaryDirectory() as path:
            name = Path(path)/"temporary"
            with redirect_stdout(io.StringIO()) as out:
                probe.make_key(name)
            with self.assertRaises(FileExistsError):
                probe.make_key(name)
            key, inbox = probe.take_key(name)
            self.assertEqual(out.getvalue().split(),
                             [probe.public(key), bytes(inbox.public_key).hex()])
            self.assertFalse(name.exists())

    def test_cross_check(self):
        for slow in (False, True):
            plan = probe.plan(slow)
            sent = {i: (at, at, "relay") for i, (_, at) in enumerate(plan)}
            seen = {i: at+10_000_000 for i, (_, at) in enumerate(plan)}
            ack = {i: (at+20_000_000, "relay") for i, (_, at) in enumerate(plan)}
            rows = [dict(scope="paired-iroh", role=name,
                         **probe.summary(plan, sent, seen, ack, 0, 0))
                    for name in ("win", "mac")]
            for row in rows:
                if slow:
                    row.update(mode="slow", freshness=probe.freshness(plan, seen))
            self.assertEqual(sum(p["ack"] for p in audit.pair(rows)), 2*len(plan))
            rows[0]["scope"] = "mac-loopback"
            with self.assertRaises(ValueError):
                audit.pair(rows)
            rows[0]["scope"] = "paired-iroh"
            rows[0]["phases"][0]["received"] -= 1
            with self.assertRaises(ValueError):
                audit.pair(rows)


if __name__ == "__main__":
    unittest.main()
