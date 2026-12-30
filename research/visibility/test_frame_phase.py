"""Independent first-eligible-frame enumeration, including exact boundaries."""
import json
from pathlib import Path
import random
import runpy
import unittest

root = Path(__file__).resolve().parent
api = runpy.run_path(str(root / "frame_phase.py"))
phase_range, replay = api["phase_range"], api["replay"]
B, D = api["B"], api["release"]["D"]


def reference(times, hz):
    # At a breakpoint the corresponding write is eligible in that very frame.
    points = sorted({0, B} | {hz * t % B for t in times})
    advances, maxima, counts = [], [], []
    width = 0
    for start, end in zip(points, points[1:]):
        # Last generation in each occupied frame wins. No wrapped final gap.
        frames = {}
        for i, t in enumerate(times):
            frames[(hz*t - start + B-1)//B] = i
        keys = list(frames)
        gaps = [b-a for a, b in zip(keys, keys[1:])]
        over = sum(g*B > D*hz for g in gaps)
        advances.append(len(keys))
        maxima.append(max(gaps, default=0))
        counts.append(over)
        width += (end-start) if over else 0
    return dict(advances=[min(advances), max(advances)],
                max_gap_frames=[min(maxima), max(maxima)],
                over_count=[min(counts), max(counts)], over_width=width)


class PhaseTests(unittest.TestCase):
    def compare(self, times, hz):
        row = phase_range(times, hz)
        for field, value in reference(times, hz).items():
            self.assertEqual(row[field], value, (times, hz, field))
        return row

    def test_perfect_half_rate(self):
        for hz in api["RATES"]:
            row = self.compare([i*D for i in range(21)], hz)
            self.assertEqual(row["over_width"], B if hz % 20 else 0)
            self.assertEqual(row["over_count"], [hz % 20]*2)

    def test_single_nanosecond_and_wrap(self):
        self.assertEqual(self.compare([0, D], 120)["over_width"], 0)
        for a in (0, 1, B-1, 10**17-1):
            row = self.compare([a, a+D+1], 120)
            self.assertEqual(row["over_width"], 120)
            self.assertEqual(row["max_gap_frames"], [6, 7])
        self.assertEqual(self.compare([0, D-1], 120)["over_count"], [0, 0])

    def test_coincident_changes(self):
        row = self.compare([0, D, 2*D], 90)
        self.assertEqual(row["over_count"], [1, 1])
        self.assertEqual(row["over_width"], B)
        self.assertEqual(self.compare([0, 0, 1, D], 60)["advances"], [2, 3])

    def test_no_continuous_service(self):
        for times in ([], [17], [10, 10, 10], [1, 2, 3]):
            row = self.compare(times, 90)
            self.assertLessEqual(row["advances"][0], 1)
            self.assertEqual(row["max_gap_frames"][0], 0)
        self.assertEqual(self.compare([0, B, B+D], 90)["over_width"], B)

    def test_bad_inputs(self):
        for times, hz in (([2, 1], 90), ([-1], 90), ([1.0], 90), ([0], 0), ([], True)):
            self.assertRaises(ValueError, phase_range, times, hz)
        self.assertRaises(ValueError, list, replay(root/"twin-mac.jsonl"))

    def test_random_breakpoints(self):
        rng = random.Random(617)
        for _ in range(250):
            times = sorted(rng.randrange(4*D) for _ in range(rng.randrange(25)))
            self.compare(times, rng.randrange(1, 300))

    def test_separate_phases_and_merged_writes(self):
        rows = list(api["single_stop"](replay(root.parents[1]/"analysis"/"release-windows.jsonl",
                                               [90, 120])))
        self.assertEqual(len(rows), 12)
        guard = next(r for r in rows if r["hz"] == 90 and r["clock"] == "live"
                     and r["policy"] == "guard")
        self.assertEqual(guard["over_count"], [11, 21])
        self.assertEqual(guard["over_widths"], [B]*4)
        dual = next(r for r in rows if r["clock"] == "live" and r["mode"] == "dual")
        self.assertEqual((dual["writes"], dual["advances"]), (320, [319, 319]))

    def test_all_mac_rows(self):
        self.compare_trace(root / "release-mac.jsonl")

    def test_all_windows_rows(self):
        self.compare_trace(root.parents[1] / "analysis" / "release-windows.jsonl")

    def compare_trace(self, path):
        traces = {(r["first"], r["case"], r["mode"]): r
                  for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
        rows = list(replay(path))
        self.assertEqual(len(rows), 60 * len(api["RATES"]))
        for row in rows:
            r = traces[row["first"], row["case"], row["mode"]]
            if row["clock"] == "live":
                times = [t for t, ids in r["batches"][row["policy"]] for _ in ids]
            else:
                reads = api["release"]["first_reads"](r["hops"])
                times = list(api["release"]["ideal"](reads, row["policy"]).values())
            for field, value in reference(times, row["hz"]).items():
                self.assertEqual(row[field], value, row)


if __name__ == "__main__":
    unittest.main()
