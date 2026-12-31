"""Replay synthetic Windows handoffs on a single monotonic clock."""
from itertools import combinations
from pathlib import Path
import json
import unittest


def archive(name="handoff"):
    path = Path(__file__).with_name(name + "-windows.jsonl")
    return [json.loads(line) for line in path.read_text(encoding="ascii").splitlines()]


def key(row):
    return row["mode"], row["switch"], *row["kib"][1:3]


def delays(row, sender, ack=False):
    if ack:
        return row["ends"][sender]["ack_us"]
    return row["ends"][sender ^ 1]["received_us"]


def stage_slots(row, edge):
    switch = row["switch"]
    if switch in ("Split","OldSilent","NewSilent"):
        assert row["mode"] == "D"
        if edge == 3:
            return [i//2 for i in range(160)] + ([] if switch == "OldSilent" else list(range(80,96)))
        return ([] if switch == "NewSilent" else list(range(80,96))) + [96+i//2 for i in range(128)]
    old,new = {"Stable":(160,160), "Cut":(80,80), "Overlap":(96,80), "Gap":(80,96)}[switch]
    a,b = (0,old) if edge == 3 else (new,160)
    if row["mode"] == "T":
        return [a+4*i//5 for i in range((b-a)*5//4)]
    return [a+i//2 for i in range(2*(b-a))]


def generations(row, side, ack=False, mute=None):
    """Merge two appointments and both lanes, including time before a T copy."""
    first = {}
    for edge in (3, 4):
        slots = stage_slots(row,edge)
        for i, us in enumerate(delays(row, 2 * edge + side, ack)):
            g = slots[i]
            if us is None or (edge == mute and 80 <= g < 96):
                continue
            if row["mode"] == "T":
                us += (20 * i - 25 * (g - slots[0])) * 1000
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
        totals = [0] * 6
        for edge, (a,b) in enumerate(((0,3),(1,4),(2,5),(0,2),(1,2))):
            n = 140 if edge < 3 else len(stage_slots(r,edge))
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

    def test_split_coverage(self):
        for switch, counts in (("Split",(176,144)), ("OldSilent",(160,144)), ("NewSilent",(176,128))):
            r = {"mode":"D", "switch":switch, "ends":[{} for _ in range(10)]}
            for edge, n in zip((3,4),counts):
                self.assertEqual(len(stage_slots(r,edge)), n)
                r["ends"][2*edge+1]["received_us"] = [1000]*n
            self.assertEqual(len(generations(r,0)), 160)
            self.assertEqual(len(generations(r,0,mute=3)), 144 if switch=="NewSilent" else 160)
            self.assertEqual(len(generations(r,0,mute=4)), 144 if switch=="OldSilent" else 160)

    def test_meter_summaries(self):
        meter, split = archive("handoff-meter"), archive("handoff-split")
        cases = ["Cut","Overlap","Split","OldSilent","NewSilent"]
        self.assertEqual([r["switch"] for r in split], cases + cases[::-1])
        self.assertEqual([sum(r["pose_late"]) for r in split], [0,14,0,0,0,0,0,0,13,0])
        for i,r in enumerate(split):
            self.assertEqual((r["mode"],r["c"]), ("D",56))
            self.assertEqual(r["stage_ok"], [160,155 if i==8 else 160])
            if r["switch"] == "Split":
                self.assertEqual(r["mute_ok"], [[160,160],[160,160]])
        self.assertEqual(len(meter), 12)
        self.assertEqual(sum(r["first"]["packets"] for r in meter+split), 17069)
        for r in meter+split:
            for part in [r["sent"],r["first"],*r.get("replay",[])]:
                self.assertEqual(part["charged_bytes"],r["first"]["charged_bytes"])
                p = part["period_ns"]
                work = part["peak_bytes"]*p - part["peak_span_ns"]
                self.assertEqual(part["needed_burst"], (work+p-1)//p)
                self.assertEqual(part["wait_ns"], max(0,work-2048*p))
                for w in part["windows"]:
                    self.assertEqual(w["slack"], 2048+w["ms"]*10**6//p-w["bytes"])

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
