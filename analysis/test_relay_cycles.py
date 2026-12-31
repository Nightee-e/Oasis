"""Independent continuous-time prefix and cross-cycle tests. Offline."""
import csv
import io
from itertools import product
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from reserved_gate import Calendar, Gate
import relay_guard as g
import relay_cycles as c
from test_relay_guard import independent


def reverse_prefix(fixed, q, rate, epochs):
    """Independent direction: latest legal placements starting from the last job."""
    end = epochs*c.CYCLE + g.SPARE
    reversed_fixed = ((end-i*c.CYCLE-t, n) for i in reversed(range(epochs))
                      for t, n in reversed(fixed))
    calendar = Calendar.build(reversed_fixed, g.ceildiv(g.NS, rate), g.BURST)
    gate = Gate(calendar)
    for j in reversed(range(epochs*g.N)):
        latest = end - j*g.STEP
        if gate.place(latest-g.SPARE, latest, q) is None:
            return False
    return True


class Cycles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixed, cls.q = g.assumptions()
        cls.rows = list(c.solve())

    def test_bucket_carry(self):
        empty = Calendar.build([], 10, 6)
        self.assertEqual(Gate(empty, initial_debt=56).place(0, 50, 3), 26)
        fixed = Calendar.build([(3, 5)], 10, 6)
        self.assertEqual(fixed.due[0], 13)
        self.assertEqual(Gate(fixed, initial_debt=13).place(0, 100, 1), 13)
        for cal, debt in ((fixed, 14), (fixed, -1), (empty, 61), (fixed, 1.0)):
            with self.assertRaises(ValueError):
                Gate(cal, initial_debt=debt)

    def test_exhaustion(self):
        for rate, rounds, failed in ((38*1024, 3, 416), (38977, 553, 88416)):
            self.assertIsNone(c.cold_prefix(self.fixed, self.q, rate, rounds-1))
            self.assertEqual(c.cold_prefix(self.fixed, self.q, rate, rounds), failed)
            self.assertTrue(reverse_prefix(self.fixed, self.q, rate, rounds-1))
            self.assertFalse(reverse_prefix(self.fixed, self.q, rate, rounds))
        size = sum(n for _, n in self.fixed) + self.q*g.N
        self.assertEqual(size, 155904)
        self.assertGreater(size*g.ceildiv(g.NS, 38977), c.CYCLE)
        self.assertLessEqual(size*g.ceildiv(g.NS, 38978), c.CYCLE)

    def test_any_adjacent_faults(self):
        slots = sorted((t % c.CYCLE, n) for t, n in self.fixed)
        self.assertEqual(slots[0], (404000, 703))
        self.assertEqual(len(slots), 140)
        for row in self.rows:
            cal = Calendar.build(slots, row["period_ns"], g.BURST)
            debt, loss = row["initial_debt_ns"], row["target"]
            traces = []
            for ts, end, missed, age in c.plans(cal, self.q, loss, debt):
                self.assertLessEqual(end, debt)
                self.assertLessEqual(missed, loss)
                self.assertLessEqual(age, row["peak_age_ns"])
                self.assertEqual((ts[0].at, ts[-1].at), (0, c.CYCLE-g.STEP))
                events = sorted(slots+[(t.at, self.q) for t in ts])
                # Closed form of the virtual finish: either initial carry plus
                # all work, or one event's timestamp plus its suffix work.
                suffix, high = 0, 0
                for at, size in reversed(events):
                    suffix += size*cal.period
                    high = max(high, at+suffix)
                self.assertEqual(max(0, max(high, debt+suffix)-c.CYCLE), end)
                traces.append(events)
            self.assertEqual(len(traces), 33)
            for a, b in product(traces, repeat=2):
                combined = a + [(at+c.CYCLE, n) for at, n in b]
                self.assertTrue(independent(combined, cal.period, cal.burst))

    def test_published(self):
        self.assertEqual([(row["target"], row["min_Bps"]) for row in self.rows],
                         [(2, 38978), (1, 41199), (0, 49953)])
        result = io.StringIO()
        out = csv.DictWriter(result, fieldnames=list(self.rows[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(self.rows)
        self.assertEqual(result.getvalue(), (HERE / "relay-cycles.csv").read_text("ascii"))


if __name__ == "__main__":
    unittest.main()
