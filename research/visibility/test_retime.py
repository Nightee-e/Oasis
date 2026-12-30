"""Brute-force small cases and verify both certificates from loaded calendars."""
from collections import Counter
from itertools import product
from pathlib import Path
from random import Random
import sys
import unittest

import retime as c
from test_floor_check import tables


class RetimeTests(unittest.TestCase):
    def test_brute_force(self):
        rng = Random(14992)
        for _ in range(150):
            n = rng.randrange(2, 7)
            slots = [rng.randrange(3) for _ in range(n)]
            vacant = [t for t, size in enumerate(slots) for _ in range(size)]
            rng.shuffle(vacant)
            old = dict(enumerate(vacant[:rng.randrange(6)]))
            windows = {}
            for i in range(rng.randrange(1, 6)):
                a = rng.randrange(n)
                windows[i] = (a, a + rng.randrange(n))
            choices = [[t % n for t in range(a, b + 1) if slots[t % n]]
                       for a, b in windows.values()]
            optimum = min((sum(i in old and old[i] != t for i, t in enumerate(ticks))
                           for ticks in product(*choices)
                           if all(v <= slots[t] for t, v in Counter(ticks).items())),
                          default=None)
            if optimum is None:
                with self.assertRaises(ValueError):
                    c.schedule(windows, old, slots)
            else:
                pos, prices = c.schedule(windows, old, slots)
                self.assertEqual(c.certificate(windows, old, slots, pos, prices), optimum)

    def test_incorrect_price(self):
        windows = {0: (0, 1), 1: (0, 0)}
        old = {0: 0}
        pos, prices = c.schedule(windows, old, [1, 1])
        self.assertEqual(c.certificate(windows, old, [1, 1], pos, prices), 1)
        with self.assertRaises(ValueError):
            c.certificate(windows, old, [1, 1], pos, [0, 0])

    def test_full_duals(self):
        _, slots, phase, _ = c.r["core"]["p"]["J"]["pattern"](90, 3)
        masks = c.r["read"](c.WIN / "win-peak.csv")
        summary = c.r["read"](c.HERE / "retime.csv")
        lags = dict(tables())
        for gate in ("original", "early"):
            row, = [r for r in summary if (r["input"], r["selection"]) == (gate, "stable")]
            lag = lags[gate + "-rotated"]
            data = c.pack(c.r["core"]["build"](phase, slots, lag)[0])
            old = c.timing(c.verify(data, phase, slots, lag), phase)
            desired = c.r["selection"](masks, gate + "_peak")
            windows = c.intervals(desired, phase, lag, int(row["peak"]))
            positions, prices = c.schedule(windows, old, slots)
            raw = c.retain_positions(data, slots, positions)
            seen = c.verify(raw, phase, slots, lag)
            self.assertEqual(c.audit(seen), [int(row[k]) for k in c.FIELDS[2:10]])
            self.assertEqual(c.timing(seen, phase), positions)
            bound = c.certificate(windows, old, slots, positions, prices)
            self.assertEqual(bound, int(row["moved"]))
            lost = len(old.keys() - positions.keys())
            self.assertEqual(lost, int(row["replaced"]))
            edits = sum(c.at(raw, i) != c.at(data, i) for i in range(c.N))
            self.assertEqual(edits, lost + bound)
            self.assertEqual(edits, int(row["changed"]))


def audit(folder):
    # Use offsets relative to the nominal generation, not the solver's windows.
    _, slots, phase, _ = c.r["core"]["p"]["J"]["pattern"](90, 3)
    lags = dict(tables())
    for gate in ("original", "early"):
        key = gate + "-rotated"
        lag = lags[key]
        prices = (folder / (key + "-prices.bin")).read_bytes()
        c.check(len(prices) == c.T, "length")
        base = c.pack(c.r["core"]["build"](phase, slots, lag)[0])
        old = c.verify(base, phase, slots, lag)
        raw = (folder / (key + ".bin")).read_bytes()
        now = c.verify(raw, phase, slots, lag)
        target = 356 if gate == "original" else 359
        c.check(c.audit(now)[6] == target, "peak age")
        value = -sum(x * y for x, y in zip(slots, prices))
        for g in range(c.K):
            selected = [j for j, x in enumerate(now[g::c.K]) if x]
            prev = selected[-1] - 90
            for j in selected:
                i = j * c.K + g
                r = j * 100 + phase[g]
                value += min(prices[(r + w) % c.T] + int(old[i] != 0 and w + 10 != old[i])
                             for w in range(lag[i], 63) if (j - prev) * 100 + 10 + w <= target
                             and slots[(r + w) % c.T])
                prev = j
        changed = sum(c.at(base, i) != c.at(raw, i) for i in range(c.N))
        lost = sum(bool(a) and not b for a, b in zip(old, now))
        moved = sum(bool(a) and bool(b) and a != b for a, b in zip(old, now))
        c.check(value == moved and changed == lost + moved, "dual certificate")
        print(gate, "replaced", lost, "moved", moved, "entries", changed)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        audit(Path(sys.argv.pop()))
    unittest.main()
