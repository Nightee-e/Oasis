"""Independent interval oracle and optional comparison with Rust governor."""
import io
import json
from pathlib import Path
import random
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_envelope as env

def fixtures():
    rng = random.Random(742)
    yield 56, [(0, 2048), (0, 1)]
    yield 56, [(0, 2048), (17439, 1)]
    yield 56, [(0, 1), (17439, 1), (17439, 1500)]
    for k in [28, 45, 50, 56, 66, 76, 112]:
        for _ in range(8):
            t, trace = 0, []
            for _ in range(40):
                t += rng.choice([0, 1, 1000000, 8000000, 25000000, 400000000])
                trace.append((t, rng.randint(1, 2048)))
            yield k, trace


class TestEnvelope(unittest.TestCase):
    def test_both_timelines(self):
        rows = env.read(io.StringIO("first_ns,sent_ns,bytes\r\n0,17439,1\r\n0,0,2048\r\n"))
        r = env.report(rows, 56)
        self.assertEqual(r["observed_max_ns"], 17439)
        self.assertEqual(r["first"]["wait_ns"], 17439)
        self.assertIsNone(r["first"]["min_Bps"])
        self.assertEqual(r["sent"]["wait_ns"], 0)
        self.assertEqual(r["sent"]["min_Bps"], 57343)

    def test_bad_input(self):
        for data in ["", "1,0,3", "-1,0,3", "0,1,0", "1,2,2049", "0,2,4,2", "0,,1"]:
            with self.assertRaises(ValueError):
                env.read(io.StringIO("first_ns,sent_ns,bytes\n"+data))
        with self.assertRaises(ValueError):
            env.report([(0, 0, 1)], 0)

    def test_all_intervals(self):
        for k, trace in fixtures():
            r = env.audit(trace, k)
            p = r["period_ns"]
            spans = []
            for i, (a, _) in enumerate(trace):
                size = 0
                for b, n in trace[i:]:
                    size += n
                    spans.append((b-a, size))
            work = max(n*p-d for d, n in spans)
            self.assertEqual(r["needed_burst"], (work+p-1)//p)
            self.assertEqual(r["wait_ns"], max(0, work-env.BURST*p))
            max_p = min([env.NS]+[d//(n-env.BURST) for d, n in spans if n > env.BURST])
            self.assertEqual(r["min_Bps"], (env.NS+max_p-1)//max_p if max_p else None)
            for w in r["windows"]:
                self.assertEqual(w["bytes"], max(n for d, n in spans if d <= w["ms"]*10**6))

    def test_handpicked_widths_can_miss(self):
        r = env.audit([(0, 1024), (2000000, 1200)], 56)
        self.assertGreater(r["wait_ns"], 0)
        self.assertTrue(all(w["slack"] >= 0 for w in r["windows"]))

    @unittest.skipUnless("--rust" in sys.argv, "pass --rust <stage_envelope> to compare governor")
    def test_rust(self):
        binary = sys.argv[sys.argv.index("--rust")+1]
        for k, trace in fixtures():
            lines = "at_ns,bytes\n"+"".join(f"{a},{n}\n" for a, n in trace)
            r = subprocess.run([binary, str(k)], input=lines, text=True,
                               capture_output=True, check=True)
            self.assertEqual(env.audit(trace, k), json.loads(r.stdout))


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1] if "--rust" in sys.argv else sys.argv)
