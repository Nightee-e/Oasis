"""Check age independently via a receiver consuming arrivals in wall-clock order."""
import csv
import json
from pathlib import Path
import random
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import split_check as s


def age_oracle(times):
    latest = -1
    maximum = 0
    for at, g in sorted((g*s.US+t, g) for g, t in enumerate(times)):
        if latest < g:
            if latest >= 0:
                maximum = max(maximum, at-latest*s.US)
            latest = g
    return maximum


class SplitCheck(unittest.TestCase):
    def test_two_egress_archives(self):
        for name, age_file, late in (("split","split",27),("core","core-split",17)):
            path = HERE / f"handoff-{name}-windows.jsonl"
            cases = [json.loads(line) for line in path.read_text(encoding="ascii").splitlines()]
            with (HERE / f"handoff-{age_file}-age-windows.csv").open(encoding="ascii") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows),10)
            self.assertEqual(sum(int(row["pose_late"]) for row in rows),late)
            for e,r in zip(cases,rows,strict=True):
                self.assertEqual(e["switch"],r["plan"])
                self.assertEqual(sum(e["pose_late"]),int(r["pose_late"]))
                self.assertEqual(e["pose_late"][4],int(r["pose_C_late"]))
                self.assertEqual(e["stage_ok"],[160-int(r[k]) for k in ("to_C_late","from_C_late")])
                self.assertGreaterEqual(int(r["age_us"]),s.US)
                if r["plan"] == "Split":
                    self.assertEqual(int(r["masked_late"]),0)
                    self.assertGreaterEqual(int(r["masked_age_us"]),int(r["age_us"]))
                    self.assertEqual(e["mute_ok"],[[160,160],[160,160]])

    def test_age(self):
        rng = random.Random(151)
        for _ in range(1000):
            seq = [rng.randrange(s.US)] + [rng.randrange(8*s.US) for _ in range(30)]
            self.assertEqual(s.age(seq), age_oracle(seq))
        self.assertEqual(s.age([0, 25000, 0, 0]), 50000)

    def test_first(self):
        out = [s.measure(r) for r in s.initial()]
        self.assertEqual([r["pose_late"] for r in out], [0, 17, 12, 0])
        self.assertEqual([r["from_C_late"] for r in out], [0, 0, 4, 0])
        self.assertEqual([r["age_us"] for r in out], [26067, 61415, 101026, 26446])
        self.assertEqual([r["masked_age_us"] for r in out], [None, 74557, 150593, None])

    def test_split(self):
        def sample(plan, counts):
            ends = []
            for n in [140]*3+list(counts):
                for _ in range(2):
                    ends.append(dict(received_us=[100]*n, ack_us=[201000]*n))
            return dict(mode="D", kib=[56]*3+[28]*3, switch=plan, ends=ends)
        cases = [sample(name, counts) for counts, (name, _, _) in s.SHAPES.items()]
        split = cases[2]
        # One late copy on each path, at different generations.
        split["ends"][7]["received_us"][160] = 51000
        split["ends"][9]["received_us"][1] = 53000
        lines = ["meter []", "test output"]+[json.dumps(r) for r in cases+cases[::-1]]
        rows = s.local(lines)
        self.assertEqual(rows[2]["to_C_late"], 0)
        self.assertEqual(rows[2]["masked_late"], 2)
        self.assertEqual(rows[2]["masked_max_us"], 53000)
        self.assertEqual(rows[2]["masked_age_us"], 75100)
        for result in (rows[3], rows[4]):
            self.assertIsNone(result["masked_age_us"])
        with self.assertRaises(ValueError):
            s.local(lines[:-1])
        with self.assertRaises(ValueError):
            s.local(['{"first":{}}'])
        with self.assertRaises(ValueError):
            split["ends"][7]["received_us"].pop()
            s.measure(split)


if __name__ == "__main__":
    unittest.main()
