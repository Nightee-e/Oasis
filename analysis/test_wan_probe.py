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
