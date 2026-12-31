"""Brute-force interval and relative-phase checks on small traces."""
import itertools
import json
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import split_budget as sb
from stage_envelope import BURST, audit


def brute(events, p, period, count, jitter):
    maximum = BURST
    # Outside this phase range, moving the new flow closer can only increase demand.
    for phase in range(events[0][0]-count*period-jitter, events[-1][0]+1):
        for shifts in itertools.product(range(jitter+1), repeat=count):
            timeline = [(t, n, 0) for t, n in events]
            timeline.extend((phase+i*period+d, 0, 1) for i, d in enumerate(shifts))
            timeline.sort()
            for i, (start, _, _) in enumerate(timeline):
                size = extra = 0
                for at, n, m in timeline[i:]:
                    size += n
                    extra += m
                    left = BURST+(at-start)//p-size
                    if left < 0:
                        return -1
                    if extra:
                        maximum = min(maximum, left//extra)
    return maximum


class Budget(unittest.TestCase):
    def test_phase(self):
        rng = random.Random(309)
        for k in range(100):
            p = rng.randint(1, 4)
            step = rng.randint(1, 5)
            count = rng.randint(1, 3)
            jitter = rng.randint(0, 3)
            events = sorted((rng.randrange(10), rng.randint(1, 1200)) for _ in range(4))
            self.assertEqual(sb.exact(events, p, step, count, jitter),
                             brute(events, p, step, count, jitter))
        self.assertEqual(sb.exact([], 17439), (2048+375000000//17439)//16)
        self.assertEqual(sb.exact([], 17439, jitter=25_000_000), 1024)

    def test_bounds(self):
        rng = random.Random(403)
        for k in (28, 56, 76, 112):
            for _ in range(12):
                trace = [(i*28000000+rng.randrange(1000000), rng.randint(300, 760))
                         for i in range(64)]
                info = audit(trace, k)
                for j in (0, 4_000_000, 25_000_000):
                    lo, hi = sb.bounds(info, jitter=j)
                    q = sb.exact(trace, info["period_ns"], jitter=j)
                    self.assertLessEqual(lo, q)
                    self.assertLessEqual(q, hi)

    def test_local(self):
        lines = ["meter [[0,0,512]]", json.dumps({"switch": "Split", "mode": "D",
                                                 "kib": [56]*3})]
        self.assertEqual(len(sb.private(lines*2)), 8)
        with self.assertRaises(ValueError):
            sb.private(lines)

    def test_evidence(self):
        split, meter = sb.load()
        self.assertEqual(sum(r["first"]["packets"] for r in split+meter), 17069)
        self.assertEqual(sum(2+len(r.get("replay", [])) for r in split+meter), 52)
        for r in meter:
            sb.validate(r)
        results = list(sb.compare(split))
        self.assertEqual([(r["extra_total_B"], r["extra_peak400_B"],
                           r["guaranteed_B"], r["ceiling_B"]) for r in results[::4]],
                         [(1300, 1973, 93, 161), (1489, 1900, 117, 159)])
        split[0]["sent"]["period_ns"] -= 1
        with self.assertRaises(ValueError):
            sb.validate(split[0])


if __name__ == "__main__":
    unittest.main()
