"""Guard the separation between idle transport estimates, handshakes and pose RTT."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_sessions import summary, pair, load


def records(trial):
    return load([HERE / f"wan-{trial}-{machine}.jsonl" for machine in ("mac", "windows")])


class Sessions(unittest.TestCase):
    def test_timeouts(self):
        rows = list(summary(["time6", "time7"]))
        self.assertEqual([(r["machine"], r["dial_us"]) for r in rows if r["dialer"]],
                         [("mac", 15001246), ("windows", 14999322)])
        for r in rows:
            self.assertNotIn("p50_ms", r)
            self.assertEqual(r["result"], "TimeoutError")
        with self.assertRaises(ValueError):
            list(pair("time6", records("time7")))

    def test_idle(self):
        rows = list(summary(["time8", "time9"]))
        self.assertEqual([r["attempts"] for r in rows], [3, 0, 3, 0])
        self.assertEqual([r["p50_ms"] for r in rows], [610, 673, 1799, 2211])
        for r in rows:
            self.assertEqual(r["selected"], "relay")
            self.assertEqual(r["samples"], 31)
            self.assertEqual(r["direct"], 0)
            self.assertEqual(r["ip_added"], 0)
            self.assertNotIn("dial_us", r)

    def test_reject_mixed_trials(self):
        with self.assertRaises(ValueError):
            list(pair("time9", records("time8")))
        for key, value in (("run", "0123456789abcdef"), ("payloads", 1),
                           ("selected_rtt_ms", []), ("scope", "paired-iroh")):
            r = records("time8")
            r[0][key] = value
            with self.assertRaises(ValueError):
                list(pair("time8", r))


if __name__ == "__main__":
    unittest.main()
