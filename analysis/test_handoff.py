"""Replay synthetic Windows handoffs on a single monotonic clock."""
from itertools import combinations
from pathlib import Path
import json
import unittest


def archive():
    path = Path(__file__).with_name("handoff-windows.jsonl")
    return [json.loads(line) for line in path.read_text(encoding="ascii").splitlines()]


def key(row):
    return row["mode"], row["switch"], *row["kib"][1:3]


def delays(row, sender, ack=False):
    if ack:
        return row["ends"][sender]["ack_us"]
    return row["ends"][sender ^ 1]["received_us"]


def generations(row, side, ack=False):
    """Merge two appointments and both lanes, including time before a T copy."""
    first = {}
    for edge in (3, 4):
        offset = 0 if edge == 3 else (96 if row["switch"] == "Gap" else 80)
        for i, us in enumerate(delays(row, 2 * edge + side, ack)):
            if us is None:
                continue
            if row["mode"] == "T":
                g = 4 * i // 5
                us += (20 * i - 25 * g) * 1000
            else:
                g = i // 2
            g += offset
            first[g] = min(first.get(g, us), us)
    return first


def timely(times, limit):
    return sum(t is not None and t <= limit for t in times)


class Handoff(unittest.TestCase):
    def test_windows(self):
        data = archive()
        cases = []
        for mode, single, double in (("T",45,66), ("D",50,76)):
            cases.extend((mode, s, 56, 56) for s in ("Stable","Cut","Overlap","Gap"))
            cases.extend([(mode,"Overlap",56,double), (mode,"Cut",single,56), (mode,"Cut",28,56)])
        self.assertEqual([key(r) for r in data], cases + cases[::-1])
        for r in data:
            with self.subTest(case=key(r)):
                self.check_wire(r)
                self.check_receipts(r)

    def check_wire(self, r):
        self.assertEqual(r["kib"][0:1] + r["kib"][3:], [56,28,28,28])
        samples = r["samples"]
        self.assertEqual(len(samples), 5)
        for (start, counts, end), ms in zip(samples, (0,2000,2400,4001,6500)):
            self.assertEqual(len(counts), 6)
            self.assertLessEqual(ms * 10**6, start)
            self.assertLessEqual(start, end)
        for (lo, before, t), (u, after, hi) in combinations(samples,2):
            self.assertLess(t, u)
            for x, y, cap in zip(before, after, r["kib"]):
                self.assertLessEqual(x, y)
                self.assertLessEqual(y - x, 2048 + (hi-lo) * cap * 1024 // 10**9)

    def check_receipts(self, r):
        self.assertEqual(len(r["ends"]), 10)
        old, new = {"Stable":(10,0), "Cut":(5,5), "Overlap":(6,5), "Gap":(5,4)}[r["switch"]]
        unit = 20 if r["mode"] == "T" else 32
        totals = [0] * 6
        for edge, (a,b) in enumerate(((0,3),(1,4),(2,5),(0,2),(1,2))):
            n = [140,140,140,old*unit,new*unit][edge]
            for host in (a,b):
                totals[host] += n * ((450 if edge < 3 else 198) + 38)
            for side in (0,1):
                sender = 2*edge + side
                received, ack = delays(r, sender), delays(r, sender, True)
                self.assertEqual((len(received), len(ack)), (n,n))
                for d, t in zip(received, ack):
                    self.assertIsNotNone(d)
                    self.assertIsNotNone(t)
                    self.assertLessEqual(0, d)
                    self.assertLessEqual(d, t)
        for h, minimum in enumerate(totals):
            self.assertGreaterEqual(r["samples"][-1][1][h] - r["samples"][0][1][h], minimum)
        planned = set(range(160))
        if r["switch"] == "Gap":
            planned -= set(range(80,96))
        for side in (0,1):
            arrived, ack = generations(r,side), generations(r,side,True)
            self.assertEqual(set(arrived), planned)
            self.assertEqual(set(ack), planned)
            self.assertTrue(all(arrived[g] <= ack[g] for g in planned))

    def test_delayed_second_copy_does_not_reset_deadline(self):
        r = {"mode":"T", "switch":"Overlap", "ends":[{} for _ in range(10)]}
        r["ends"][7]["received_us"] = [None] * 100 + [None,30001]
        r["ends"][9]["received_us"] = [52000]
        self.assertEqual(generations(r,0), {80:50001})
        r["ends"][9]["received_us"] = [50000]
        self.assertEqual(generations(r,0), {80:50000})

    def test_reported_deadlines(self):
        failures = []
        for r in archive():
            mode, switch, b, c = key(r)
            pose_late = [140 - timely(delays(r,s),8000) for s in range(6)]
            stage_ok = [timely(generations(r,s).values(),50000) for s in (0,1)]
            if any(pose_late) or min(stage_ok) < (144 if switch == "Gap" else 160):
                failures.append((mode,b,c,pose_late,stage_ok))
        self.assertEqual(failures, [
            ("T",28,56,[0,0,67,0,0,0],[160,160]),
            ("D",56,56,[0,0,0,0,17,0],[160,160]),
            ("D",28,56,[0,0,69,0,0,0],[160,160]),
            ("D",28,56,[0,0,23,0,0,0],[86,160]),
            ("D",56,56,[0,0,0,0,12,0],[160,156]),
            ("T",28,56,[0,0,67,0,0,0],[160,160]),
        ])


if __name__ == "__main__":
    unittest.main()
