from pathlib import Path
from runpy import run_path
import csv
import unittest

HERE = Path(__file__).resolve().parent
m = run_path(str(HERE / "room_ports.py"))
w = run_path(str(HERE.parents[1] / "analysis" / "regional_clock.py"))


class RoomPorts(unittest.TestCase):
    def test_count_against_windows_clock(self):
        for mode, period in (("D", 25), ("T", 40)):
            for depth in range(7):
                for odd in ([1] if depth == 0 else [0, 1]):
                    idx = 0 if not depth else (1 if depth < 6 else 3) + odd
                    for inbound in (True, False):
                        jobs = w["batches"](depth, odd, inbound, period, 64)
                        total = sum(work * (1000 // length) for _, _, work, length in jobs)
                        self.assertEqual(total, m["load"](idx, mode))

    def test_all_positions_by_blocks(self):
        rows = list(m["verify"]())
        self.assertEqual(sum(x[7] for x in rows[:5]) * 16, 5_788_800_016)
        self.assertEqual(sum(x[7] for x in rows[5:]) * 16, 10**10)
        self.assertEqual(rows[1][-2:], (1_199_743_680, 343))
        with (HERE / "room-ports.csv").open() as f:
            self.assertEqual([m["HEADER"]] + [list(map(str, r)) for r in rows], list(csv.reader(f)))

    def test_frontier(self):
        rows = list(m["frontier"]())
        self.assertEqual(len(rows), 46)
        self.assertTrue(all(a[-1] > b[-1] for a, b in zip(rows, rows[1:])))
        self.assertEqual(rows[30][-1], 3_212_000_016)
        with self.assertRaises(ValueError):
            m["quotas"](46)
        with (HERE / "room-frontier.csv").open() as f:
            self.assertEqual([list(map(str, r)) for r in rows], list(csv.reader(f))[1:])

    def test_wrapping_blocks(self):
        for floor in (0, 15, 30, 45):
            base = min(m["quotas"](floor))
            for start in (0, 10000, 99800, 100000, 499000, 499800):
                right = {}
                for i, ids in enumerate(m["block"](start, floor)):
                    self.assertEqual(len(ids), len(set(ids)))
                    left = start + i
                    self.assertEqual(len(ids) + base, m["quotas"](floor)[m["kind"](left)])
                    for g in ids:
                        self.assertTrue(base <= g < 1250)
                        v = (left + g) % 500000
                        right[v] = right.get(v, 0) + 1
                for v, count in right.items():
                    cap = m["quotas"](floor)[m["kind"](500000 + v)]
                    self.assertLessEqual(count + base, cap)

    def test_reciprocity(self):
        for location in (0, 9999, 20005775, 999_999_999, 4_999_998_017, 9_999_999_999):
            for mode in ("D", "T"):
                other, ok = m["lookup"](location, mode)
                self.assertNotEqual(other, location)
                self.assertEqual(m["lookup"](other, mode), (location, ok))
                if mode == "T":
                    self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
