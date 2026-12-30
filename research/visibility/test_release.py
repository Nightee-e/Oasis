"""Timing and failure tests for the live consumer, without using the network."""
from pathlib import Path
import runpy
import unittest

api = runpy.run_path(str(Path(__file__).with_name("release.py")))
P, D = api["P"], api["D"]


class ReleaseTests(unittest.TestCase):
    def simulate(self, reads, lag=0):
        app = api["Consumer"]("alternate")
        # External driver presents only reads at the current instant.
        schedule = sorted(set(reads.values()) | {i*P + D for i in reads})
        for t in schedule:
            for i, at in reads.items():
                if at == t:
                    app.receive(i, at, bytes([i]))
                    app.receive(i, at, bytes([i]))
            app.poll(t, 0, lambda: t+lag)
        retained = {i:t for i,t in reads.items() if t <= i*P + D}
        for kind, batches in app.batches.items():
            expected = api["ideal"](retained, kind)
            actual = api["flatten"](batches, expected)
            self.assertEqual(actual, {i: v+lag for i,v in expected.items()})
        return app.batches

    def test_receipt_does_not_advance_without_evidence(self):
        app = api["Consumer"]("alternate")
        app.receive(0, P-1, b"a")
        self.assertEqual(app.poll(P-1, 0, lambda: P), D)
        self.assertFalse(app.state)
        app.receive(1, P+1, b"b")
        app.poll(P+1, 0, lambda: P+2)
        self.assertEqual(app.state, {"guard": b"a"})
        self.assertEqual(app.batches["guard"], [[P+2, [0]]])

    def test_late_reordered_and_last(self):
        stamps = {0: P+5, 1: P, 2: 2*P+D+1, 3: 3*P+2, 4: 4*P+7, 79: 79*P}
        self.assertEqual(self.simulate(stamps)["guard"],
                         [[P+5, [0]], [P+D, [1]], [4*P+7, [3]], [4*P+D, [4]], [79*P+D, [79]]])

    def test_same_instant_merge(self):
        reads = {1:P, 0:D, 2:D}
        batches = self.simulate(reads)["guard"]
        self.assertEqual(batches, [[D, [0, 1]], [2*D, [2]]])
        targets = api["ideal"](reads, "guard")
        result = api["metrics"](targets, reads, [0]*80, targets)
        self.assertEqual((result["writes"], result["advances"], result["merged"]), (3, 2, 1))

    def test_single_missing_and_lag(self):
        received = {i: i*P + 1 for i in range(0, 80, 2)}
        first = api["ideal"](received, "guard")
        observed = dict(first)
        observed[2] += 1
        self.simulate(received, 50)
        result = api["metrics"](observed, received, [0]*80, first)
        self.assertEqual((result["max_gap_ns"], result["intervals_over_2P"],
                          result["max_lag_ns"]), (D+1, 1, 1))

    def test_invalid_release_records(self):
        for batches in ([[D,[0,0]]], [[D,[0]]], [[D-1,[0]],[P+D,[1]]],
                        [[P+D,[1,0]]], [[4*P,[0]],[3*P,[1]]]):
            self.assertRaises(ValueError, api["flatten"], batches, {0:D, 1:P+D})

    def test_historical_traces_and_coverage(self):
        root = Path(__file__).resolve().parent
        for path in (root/"twin-mac.jsonl", root.parents[1]/"analysis"/"twin-windows.jsonl"):
            rows = list(api["check"](path))
            self.assertEqual(len(rows), 20)
            self.assertEqual(sum(not x["receipt_ok"] for x in rows), 4)
            for r in rows:
                if r["mode"] == "alternate" and r["case"] != "common":
                    self.assertLessEqual(r["guard_ideal"]["max_gap_ns"], 2*P)
                    self.assertLessEqual(r["guard_ideal"]["wait_sum_ns"],
                                         r["fixed_ideal"]["wait_sum_ns"])


if __name__ == "__main__":
    unittest.main()
