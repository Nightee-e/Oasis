import unittest

import rotated_age as c
from test_floor_check import tables, verify_peak

WIN = c.HERE.parents[1] / "analysis" / "win-rotated.csv"


class RotatedAgeTests(unittest.TestCase):
    def test_shapes(self):
        rows = c.read(WIN)
        for bad in ("0" * 23, "4" + "0" * 22, "3f", "-" + "1" * 22):
            rows[-1]["early_direct"] = bad
            with self.assertRaises(ValueError):
                c.selection(rows, "early_direct")

    def test_global_bounds_and_fixed_witnesses(self):
        masks = c.read(WIN)
        results = c.read(c.HERE / "rotated-age.csv")
        self.assertEqual(len(results), 4)
        _, slots, phase, _ = c.core["p"]["J"]["pattern"](90, 3)
        lags = dict(tables())
        for gate in ("early", "original"):
            lag = lags[gate + "-rotated"]
            total, peak = c.global_bound(gate, phase, slots, lag)
            self.assertEqual((total, peak), (104998, 359) if gate == "early" else (105955, 356))
            for method in ("direct", "path"):
                row, = [r for r in results if (r["input"], r["selection"]) == (gate, method)]
                chosen = c.selection(masks, gate + "_" + method)
                target = int(row["rejected"])
                raw = c.pack(c.floors["reorder"](chosen, phase, slots, lag, target + 1))
                ages = c.verify(raw, phase, slots, lag)
                self.assertEqual(bytes(map(bool, ages)), chosen)
                stats = c.audit(ages)
                self.assertEqual(stats, [int(row[k]) for k in c.FIELDS[2:10]])
                self.assertEqual(stats[:5], [total, c.N - total, 79 if gate == "early" else 80, 2, 0])
                self.assertEqual(stats[6], target + 1)
                if method == "direct":
                    self.assertEqual(target + 1, peak)
                if row["kind"] == "job":
                    g, j, delay, limit = (int(row[k]) for k in c.FIELDS[-4:])
                    i = j * c.K + g
                    self.assertTrue(chosen[i])
                    d = next(k for k in range(1, 91) if chosen[(i - k * c.K) % c.N])
                    self.assertEqual((delay, limit), (lag[i], target - 10 - 100 * d))
                    self.assertGreater(delay, limit)
                else:
                    witness = dict(zip(("gate", "rejected_peak", "kind", "start", "length",
                                        "forced", "capacity"), [gate, *list(row.values())[10:]]))
                    verify_peak(ages, phase, slots, lag, witness)


if __name__ == "__main__":
    unittest.main()
