"""Independent slot and failure checks. No network I/O."""
import csv
import io
from pathlib import Path
import random
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from reserved_gate import Calendar, Gate
import relay_guard as g
import relay_frontier as f


def independent(events, p, burst):
    """Alternative sliding constraint, including simultaneous arrivals."""
    sums = 0
    minimum = None
    for at, n in sorted(events):
        prefix = sums*p-at
        minimum = prefix if minimum is None else min(minimum, prefix)
        sums += n
        if sums*p-at-minimum > burst*p:
            return False
    return True


def backwards(fixed, extras, q, rate):
    """Place stages backwards, reversing the fixed slots, releases and deadlines."""
    end = 5*g.NS
    calendar = Calendar.build([(end-t, n) for t, n in reversed(fixed)],
                              g.ceildiv(g.NS, rate), g.BURST)
    gate = Gate(calendar)
    for i in reversed(range(g.N)):
        deadline = end-i*g.STEP
        for _ in range(1+int(i in extras)):
            if gate.place(deadline-g.SPARE, deadline, q) is None:
                return False
    return True


class Check(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixed, cls.q = g.assumptions()

    def test_integer_oracle(self):
        rng = random.Random(31129)
        for _ in range(1000):
            p = rng.randrange(1, 6)
            burst = rng.randrange(2, 10)
            slots = sorted((rng.randrange(15), rng.randrange(1, burst+1))
                           for _ in range(rng.randrange(5)))
            if not independent(slots, p, burst):
                with self.assertRaises(ValueError):
                    Calendar.build(slots, p, burst)
                continue
            gate = Gate(Calendar.build(slots, p, burst))
            last = 0
            for _ in range(6):
                start, stop = sorted(rng.randrange(19) for _ in range(2))
                n = rng.randrange(1, burst+1)
                possible = next((at for at in range(max(last, start), stop+1)
                                 if independent(slots+[(at, n)], p, burst)), None)
                self.assertEqual(gate.place(start, stop, n), possible)
                if possible is not None:
                    slots.append((possible, n))
                    last = possible

    def test_enumeration(self):
        masks = {sum(1 << (i-g.FIRST) for i in row) for row in f.minimal_covers()}
        # Independent enumeration of every subset, then remove redundant bits.
        valid = {x for x in range(1 << 18) if all((x >> i) & 7 for i in range(16))}
        minimal = {x for x in valid if not any((x ^ (1 << i)) in valid
                                              for i in range(18) if x & (1 << i))}
        self.assertEqual(len(minimal), 349)
        self.assertEqual(masks, minimal)

    def test_thresholds(self):
        for lost, rate in ((2, 38784), (1, 41199), (0, 49953)):
            cal = Calendar.build(self.fixed, g.ceildiv(g.NS, rate), g.BURST)
            for extras in f.necessary(lost):
                self.assertFalse(backwards(self.fixed, extras, self.q, rate-1))
            mode, repair = f.POLICIES[lost]
            normal = g.schedule(cal, self.q, mode, 4, None, repair)
            for outage in g.faults():
                ts = g.schedule(cal, self.q, mode, 4, outage, repair)
                self.assertIsNotNone(ts)
                self.assertTrue(independent(self.fixed+[(t.at, self.q) for t in ts],
                                             cal.period, cal.burst))
                if outage:
                    cut, side = outage
                    notice = (cut+4)*g.STEP
                    self.assertEqual([t for t in ts if t.at < notice],
                                     [t for t in normal if t.at < notice])
                    self.assertFalse(any(t.sent and t.job.relay == side
                                         and t.at >= notice for t in ts))
                received = set()
                for job, at, slack, sent in ts:
                    self.assertGreaterEqual(at, job.release)
                    self.assertGreaterEqual(job.release, job.generation*g.STEP)
                    self.assertGreaterEqual(slack, 0)
                    if sent and (not outage or job.relay != side or at+g.FLIGHT < cut*g.STEP):
                        received.add(job.generation)
                self.assertLessEqual(g.N-len(received), lost if outage else 0)
                self.assertEqual(set(g.reception(ts, outage)[0]), set(range(g.N))-received)

    def test_previous_only(self):
        cal = Calendar.build(self.fixed, g.ceildiv(g.NS, 40*1024), g.BURST)
        for lag, repair, lost in ((0, True, 0), (1, False, 1), (1, True, 0),
                                  (4, False, 4), (4, True, 3)):
            failure = (88, "A")
            ts = g.schedule(cal, self.q, "single", lag, failure, repair)
            self.assertEqual(len(g.reception(ts, failure)[0]), lost)
            for t in ts:
                if t.job.repair:
                    self.assertEqual(t.job.generation, 88+lag-1)
                    self.assertEqual(t.job.release, (88+lag)*g.STEP)

    def test_tables(self):
        for src, name in ((g.report, "relay-guard"), (f.solve, "relay-frontier")):
            rows = list(src())
            out = io.StringIO()
            writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
            self.assertEqual(out.getvalue(), (HERE/(name+".csv")).read_text(encoding="ascii"))


if __name__ == "__main__":
    unittest.main()
