import csv
from collections import Counter
import io
from itertools import islice
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uniform_clock as clock


class Certificate(unittest.TestCase):
    def test_public_limits(self):
        self.assertEqual(clock.cuts(), (222, 306, 3584, 34, 2507, 2522))
        for size,ns in ((596,3584), (597,1808), (598,32)):
            load = 10010*224+222*size
            self.assertEqual(19_000_000-8*load, ns)
            self.assertLess(40*((19_000_000-ns-1-8*2242240)//(size*8)), 306*29)
        self.assertLess(40*(132760//599), 306*29)

    def test_feedback_cut(self):
        # Work in ninths of one ms. Exactly six samples lie entirely inside.
        for p in range(4):
            samples = [16+25*p+100*q for q in range(-4, 90)]
            forced = [t for t in samples if t+9 >= -225 and t+72 <= 413]
            self.assertEqual(len(forced), 6)
            w = [t for t in samples if forced[0] <= t < forced[0]+9000]
            self.assertEqual(len(w), 90)
            for j in range(-1,39):
                inside = [t for t in w if 225*j <= t <= 225*j+108]
                self.assertEqual(len(inside), 1)
                self.assertEqual(inside[0] in forced, j < 2)
        for j in (-1,0):
            self.assertGreaterEqual(225*j+15*9, -225)
            self.assertLessEqual(225*j+34*9, 413)
            self.assertEqual(clock.FB[j % 20], 5000)

    def test_consecutive_samples_and_tiers(self):
        for size in (596,598):
            masks = [0]*1250
            for _, kind, g, _, _, at, _ in clock.blocks(size=size):
                if kind == "pose":
                    masks[g] |= 1 << (at//(100*clock.TICK))
            for g, mask in enumerate(masks):
                self.assertEqual(bin(mask).count("1"), 79 if g < 306 else 34)
            for high in range(306):
                for low in range(306+(high-306) % 4,1250,4):
                    self.assertEqual(masks[low] & ~masks[high], 0)

    def test_round_trip(self):
        data = io.StringIO()
        clock.write_table(csv.writer(data), clock.blocks())
        data.seek(0)
        counts, slack, missed, gaps = clock.verify(clock.read_table(csv.reader(data)))
        self.assertEqual(sum(counts.values()), 879550)
        self.assertEqual(counts["pose"], 306*79 + 944*34)
        self.assertEqual(min(slack.values()), 9*3584)
        self.assertEqual(missed, [Counter({1:306}), Counter({4:612, 5:32, 6:300})])
        self.assertEqual(gaps, [221738688, 694026720])

    def test_tight(self):
        for size, extra in ((596,3584), (597,1808), (598,32)):
            counts, slack, missed, _ = clock.verify(
                clock.blocks(extra, size=size), extra, charge=size)
            self.assertEqual(counts["pose"], 56270)
            self.assertEqual(slack["ack"], 0)
            self.assertEqual([max(m) for m in missed], [1, 6])

    def test_reject(self):
        for ns, size in ((3585,596), (33,598), (0,599)):
            with self.assertRaisesRegex(ValueError, "ack"):
                clock.verify(clock.blocks(ns, size=size), ns, charge=size)
        with self.assertRaisesRegex(ValueError, "overlap"):
            first = next(clock.blocks())
            clock.verify([first, first])
        with self.assertRaisesRegex(ValueError, "colour"):
            clock.verify(islice(clock.blocks(), 1, None))
        with self.assertRaisesRegex(ValueError, "public"):
            clock.verify(islice(clock.blocks(), 100))


if __name__ == "__main__":
    unittest.main()
