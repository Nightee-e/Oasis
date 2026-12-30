"""Exercise deadline evidence, actual decision times and historical inputs offline."""
import json
from pathlib import Path
import runpy
import unittest

root = Path(__file__).resolve().parent
api = runpy.run_path(str(root/"preview_udp.py"))
P, D = api["P"], api["D"]


class PairTests(unittest.TestCase):
    def test_late_wakeup_must_not_add_information(self):
        for delay, bit, extra in ((0, 1, 0), (1, 0, 15_000_000)):
            app = api["Preview"](50)
            for i, stamp in enumerate((D, D+1, P+D+delay)):
                app.receive(i, stamp, bytes([i]))
            t = P+D+12_000_000
            app.poll(t, 54, lambda: t+54)
            self.assertEqual(app.decisions[1], [t, bit, P+D+extra])
            self.assertEqual(app.state, bytes([bit]))

    def test_receipt_at_cutoff_is_counted(self):
        app = api["Preview"](50)
        self.assertEqual(app.poll(D, 0, lambda: D), D+1)
        self.assertEqual(app.decisions, [])
        app.receive(0, D, b"ok")
        app.receive(0, D, b"again")
        app.poll(D+1, 0, lambda: D+1)
        self.assertEqual(app.state, b"ok")
        self.assertEqual(app.decisions[0], [D+1, 0, D])

    def test_reject_incorrect_bit_and_clock(self):
        reads = {i:i*P+D for i in range(80)}
        app = api["Preview"](45)
        for i, t in reads.items():
            app.receive(i, t, bytes([i]))
        app.poll(82*P, 0, lambda: 82*P)
        rows = app.decisions
        targets, stopped = api["reconstruct"](45, reads, rows)
        self.assertIsNone(stopped)
        self.assertEqual(len(targets), 80)
        for index, new in ((0, D), (1, 1), (2, D-1)):
            modified = [r[:] for r in rows]
            modified[0][index] = new
            self.assertRaises(ValueError, api["reconstruct"], 45, reads, modified)

    def test_old_inputs_with_simulated_late_polls(self):
        for path in (root/"buffered-mac.jsonl", root.parents[1]/"analysis"/"buffered-windows.jsonl"):
            for line in path.read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                reads = api["release"]["first_reads"](r["hops"])
                q = sorted((t, i) for i, t in reads.items())
                pair = api["Pair"](r["rate"], r["first"])
                for t in range(0, 90*P, 13_000_000):
                    while q and q[0][0] <= t:
                        at, i = q.pop(0)
                        pair.receive(i, at, bytes([i]))
                    pair.poll(t, 7, lambda: t+7)
                r.update(batches=pair.latest.batches, breaks=pair.latest.breaks,
                         preview=pair.preview.batches, decisions=pair.preview.decisions)
                checked = api["analyze"](r)
                self.assertEqual(checked["rejected_at"] is None, r["case"] != "common")
                self.assertEqual(checked["preview"]["memory"]["writes"], len(reads))


if __name__ == "__main__":
    unittest.main()
