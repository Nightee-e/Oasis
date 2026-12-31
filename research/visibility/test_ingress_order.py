"""Cross-check the short formulas with direct clocks and tiny exhaustive cases."""
from itertools import permutations, product
from pathlib import Path
from runpy import run_path
import unittest

mod = run_path(str(Path(__file__).with_name("ingress_order.py")))
Packet, profile, order, reserve, lower = (mod[k] for k in
    ("Packet", "profile", "order", "reserve", "lower"))


def direct(lane, h, period, delay=(None, None, 0)):
    """Six unwrapped periods, both stages separately, pause in period four."""
    end1 = end2 = 0
    times = []
    worst = 10**12
    idx, stage, extra = delay
    for c in range(6):
        shift = c * period
        for i, p in enumerate(lane):
            pause = extra if c == 3 and i == idx else 0
            end1 = max(p.release + shift, end1) + h + pause * (stage == 1)
            end2 = max(end1, end2) + h + pause * (stage == 2)
            if c == 3:
                times.append((p, end1 - shift, end2 - shift))
            if c >= 3 and p.due:
                worst = min(worst, p.due + shift - end2)
    return times, worst


def cold(assign, h, ordered=False):
    # Arbitrary input lanes. No periodic or balanced assumption here.
    ends = [[0, 0], [0, 0]]
    worst = 10**12
    last = 0
    for s, p in assign:
        a, b = ends[s]
        start = max(a, p.release, last if ordered else 0)
        last = start
        a = start + h
        b = max(a, b) + h
        ends[s] = a, b
        if p.due:
            worst = min(worst, p.due - b)
    return worst


class TestIngressOrder(unittest.TestCase):
    def test_seam_and_saturation(self):
        for rs in ((0, 0, 16, 17), (3, 3, 4, 9), (3, 10, 10, 22)):
            lane = [Packet(i, i, r, r + 22) for i, r in enumerate(rs)]
            for h in range(6):
                self.assertEqual(list(profile(lane, h, 20)), direct(lane, h, 20)[0])
        with self.assertRaises(ValueError):
            list(profile(lane, 6, 20))

    def test_tight_single_pause(self):
        lane = [Packet(i, i, r, 25 + r if i else 0)
                for i, r in enumerate((0, 1, 2, 18))]
        for h in (2, 4, 5):
            gap = reserve([lane], h, 20)[0]
            for s in (1, 2):
                for extra in (gap, gap + 1):
                    worst = min(direct(lane, h, 20, (i, s, extra))[1]
                                for i in range(4))
                    self.assertEqual(worst, gap - extra)

    def test_all_orders_and_splits(self):
        for ds in ((16, 10, 12, 14, 8, 0), (0, 0, 15, 17, 24, 10),
                   (12, 0, 0, 0, 10, 11), (0, 18, 15, 0, 12, 7)):
            rows = [Packet(i // 3, i, i // 3 * 2, d) for i, d in enumerate(ds)]
            all_orders = [a + b for a, b in product(permutations(rows[:3]),
                                                     permutations(rows[3:]))]
            for h in (1, 3):
                for mode in ("lane", "pooled"):
                    if mode == "lane":
                        options = ([(p.group % 2, p) for p in ps] for ps in all_orders)
                    else:
                        options = (zip(sides, ps) for ps in all_orders
                                   for sides in product(range(2), repeat=6))
                    optimum = max(cold(a, h, mode == "pooled") for a in options)
                    lanes = order(rows, mode)
                    self.assertEqual(reserve(lanes, h, 100)[0], optimum)
                    self.assertEqual(sorted(p for side in lanes for p in side), rows)
                    if mode == "lane":
                        self.assertTrue(all(p.group % 2 == s for s, lane in enumerate(lanes)
                                            for p in lane))
        with self.assertRaises(ValueError):
            order([], "unknown")

    def test_overtaking_needs_separate_bound(self):
        rows = [Packet(i // 3, i, i // 3 * 2, d) for i, d in
                enumerate((16, 10, 12, 14, 8, 0))]
        self.assertEqual(reserve(order(rows, "pooled"), 3, 100)[0], -1)
        # Entry 4 starts at 2 while entries from wave 0 still await service.
        feasible = [(1, 2), (1, 1), (1, 0), (1, 5), (0, 4), (0, 3)]
        self.assertEqual(cold(((s, rows[i]) for s, i in feasible), 3), 0)

    def test_interval_bounds(self):
        for ds in ((16, 10, 12, 14, 8, 0), (0, 18, 15, 0, 12, 7)):
            rows = [Packet(i // 3, i, i // 3 * 2, d) for i, d in enumerate(ds)]
            for h in (1, 3):
                plan = mod["backlog"](order(rows, "group"), h)
                low, high, r, d, count = mod["witness"](plan, h, 2)
                self.assertEqual(sum(p.release >= r and 0 < p.due <= d for p in rows), count)
                starts = [s for s, p in plan]
                self.assertTrue(all(p.release <= s for s, p in plan))
                self.assertTrue(all(t >= s + h for s, t in zip(starts, starts[2:])))
                self.assertEqual(sorted(p for s, p in plan), rows)
                # Any two non-preemptive lanes can launch their combined k-th job
                # at max(its release, previous launch, launch two places ago + h).
                def value(seq):
                    a = b = -h
                    slack = 10**9
                    for p in seq:
                        a, b = b, max(a + h, b, p.release)
                        if p.due:
                            slack = min(slack, p.due - b - 2 * h)
                    return slack
                best = max(value(seq) for seq in permutations(rows))
                self.assertLessEqual(low, best)
                self.assertLessEqual(best, high)

    def test_wrong_cut_and_clock(self):
        rows = [Packet(i, i, 0, 15 + i) for i in range(6)]
        lanes = order(rows, "group")
        plan = mod["backlog"](lanes, 2)
        low, high, r, d, count = mod["witness"](plan, 2, 2)
        check = mod["verify"]
        check(lanes, plan, 2, low, high, r, d, count)
        with self.assertRaises(ValueError):
            check(lanes, plan, 2, low, high, r, d, count + 1)
        with self.assertRaises(ValueError):
            check(lanes, plan, 2, low, high, r, d + 1, count)
        for bad in [(0, rows[2]._replace(due=500)), (1, rows[2]), (-1, rows[2])]:
            with self.assertRaises(ValueError):
                check(lanes, plan[:2] + [bad] + plan[3:], 2, low, high, r, d, count)

    def test_missing_labels(self):
        self.assertEqual(lower([11, 13, 8], 2), 12)
        self.assertEqual(lower([], 0), 0)
        with self.assertRaises(ValueError):
            lower([2], 2)


if __name__ == "__main__":
    unittest.main()
