import csv
import io
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import source_window as sw


class Source(unittest.TestCase):
    def test_coverage(self):
        for row in sw.scenarios():
            case, route = row["case"], row["route"]
            broken = route == "via" and case in ("crash", "revoked")
            self.assertEqual(row["covered"], 8 if broken else 16)
            expected = 16 if case == "normal" else 15 if case == "stale" else 8
            self.assertEqual(row["dual"], expected)
            self.assertLessEqual(row["pooled_B"], row["separate_B"])

    def test_identity_expiry(self):
        h = 5*sw.MS
        jobs = sw.plan("via", h)
        grants = {u: (0, sw.NS) for u in "SABC"}
        source = {g: (1, g, "content") for g in range(16)}
        evidence = {(e.g, e.origin, e.target): source[e.g] for e in jobs}

        def run():
            return sw.covered(jobs, sw.MS, 4*sw.MS, grants, source, evidence)

        self.assertEqual(run()[0], {"A": 2*h, "B": 3*h})
        evidence[0, "A", "B"] = (1, 0, "different")
        self.assertEqual(run()[0], {"A": 2*h})
        del evidence[0, "S", "A"]
        self.assertEqual(run()[0], {})
        # Last possible A transmit at t+6ms. Half-open grant refuses equality.
        t = 8*sw.STEP
        for extra in (0, 1):
            grants["A"] = (0, t+6*sw.MS+extra)
            self.assertEqual(len(run()[8]), 2*extra)
        del grants["B"]
        self.assertEqual(run()[8], {"A": 2*h})

    def test_end_to_end(self):
        # A receive still fits. The third hop crosses the 50ms limit by 1ms.
        h = 17*sw.MS
        hops = sw.plan("via", h)
        grants = {u: (0, sw.NS) for u in "SABC"}
        source = {g: (1, g) for g in range(16)}
        evidence = {(e.g, e.origin, e.target): source[e.g] for e in hops}
        r = sw.covered(hops, 0, h, grants, source, evidence)
        self.assertEqual(r, [{"A": 2*h}]*16)

    def test_capacity_oracle(self):
        for k in (28, 56, 80):
            p = sw.ceildiv(sw.NS, k*1024)
            for route in ("via", "fan"):
                links = sw.streams(sw.plan(route, 5*sw.MS), "SAB")
                for key, ts in links.items():
                    width = (5 if key.endswith(".rx") else 1)*sw.MS
                    maximum = min((sw.BURST+max(0, ts[j]-ts[i]-width)//p)//(j-i+1)
                                  for i in range(len(ts)) for j in range(i, len(ts)))
                    self.assertEqual(sw.allowance(ts, k, width), maximum)

    def test_archives(self):
        for name, output in (("source-window", sw.scenarios()), ("source-roles", sw.role_fees())):
            rows = list(output)
            f = io.StringIO()
            writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
            self.assertEqual(f.getvalue(), (HERE/(name+".csv")).read_text(encoding="ascii"))


if __name__ == "__main__":
    unittest.main()
