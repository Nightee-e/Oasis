"""Oracle checks for stage_burst. No socket or external math package."""
import csv
import io
import itertools
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_burst as b
import stage_envelope as env


class Burst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.slots, cls.q = b.poses(), b.observations("all-kib")

    def test_jitter_oracle(self):
        rng = random.Random(52)
        for _ in range(80):
            p = rng.randint(1, 4)
            events = sorted((rng.randint(0, 20), rng.choice((1020, 1025, 1027, 700, 512)))
                            for _ in range(4))
            slack = b.margin(events, p)
            bounds = []
            for i, (t, _) in enumerate(events):
                size = 0
                for end, n in events[i:]:
                    size += n
                    if size > env.BURST:
                        bounds.append(end-t-(size-env.BURST)*p)
            self.assertEqual(slack, min(bounds, default=None))
            for j in (0, 1, 2, 3, 4):
                ok = True
                for shifts in itertools.product(range(j+1), repeat=len(events)):
                    moved = sorted((t+d, n) for (t, n), d in zip(events, shifts))
                    if env.peak(moved, p)[0] > env.BURST*p:
                        ok = False
                        break
                self.assertEqual(ok, slack is None or slack >= j)
        self.assertIsNone(b.margin([(0, 2048)], 17439))

    def test_replica_coverage(self):
        for n in (0, 1, 16, 80):
            whole = b.schedule("D", n, self.q, self.slots)
            split = b.schedule("D", n, self.q, self.slots, split=True)
            cut = b.schedule("D", 0, self.q, self.slots)
            self.assertEqual(b.trace(split), b.trace(cut))
            self.assertEqual(len(whole)-len(split), 2*n)
            for g in range(160):
                sides = [side for _, _, side, gen in split if gen == g and side != "friend"]
                expected = ["A", "A"] if g < 80 else ["A", "B"] if g < 80+n else ["B", "B"]
                self.assertEqual(sorted(sides), expected)
                if 80 <= g < 80+n:
                    for missing in ("A", "B"):
                        self.assertEqual(sum(side != missing for side in sides), 1)
            self.assertEqual(sum(n for _, n in b.trace(split)), 4*(self.q["pose"]+self.q["D"]))
            self.assertEqual(split[-1][0], 4_000_404_000)

    def test_overlap_horizon(self):
        for mode, budgets in (("T", (45, 56, 66, 112)), ("D", (50, 56, 76, 112))):
            for k in budgets:
                p = b.ceildiv(b.NS, k*1024)
                values = [b.margin(b.trace(b.schedule(mode, n, self.q, self.slots)), p)
                          for n in range(81)]
                self.assertEqual(values, sorted(values, reverse=True))
                for j in (0, 10**6, 4*10**6):
                    exact = max((n for n, v in enumerate(values) if v >= j), default=-1)
                    self.assertEqual(b.horizon(mode, self.q, self.slots, k, j), exact)

    def test_periodic(self):
        for mode, paths in itertools.product(("D", "T"), (1, 2)):
            rate = b.periodic(mode, self.q, self.slots, paths)
            total = self.q["pose"]+paths*self.q[mode]
            # Form a full second directly, with an incoming pose from the last second.
            at = b.trace(b.schedule(mode, 40 if paths == 2 else 0, self.q, self.slots))
            period = [(t-2*b.NS, n) for t, n in at if 2*b.NS <= t < 3*b.NS]
            self.assertEqual(sum(n for _, n in period), total)
            more = [(t+j*b.NS, n) for j in range(9) for t, n in period]
            for r in (rate, rate-1):
                p = b.ceildiv(b.NS, r)
                self.assertEqual(p*total <= b.NS and env.peak(more, p)[0] <= env.BURST*p, r == rate)

    def test_archive(self):
        data = list(b.summary())
        f = io.StringIO()
        writer = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(data)
        self.assertEqual(f.getvalue(), (b.HERE/"stage-burst.csv").read_text(encoding="ascii"))


if __name__ == "__main__":
    unittest.main()
