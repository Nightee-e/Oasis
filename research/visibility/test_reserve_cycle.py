import csv
from pathlib import Path
import sys
import unittest

import reserve_cycle as m
from test_floor_check import tables

HERE = Path(__file__).resolve().parent


def read(file):
    with (HERE/file).open(encoding="ascii", newline="") as f:
        return list(csv.DictReader(f))


def audit(path, report):
    limits = dict(tables())
    for row in read(report):
        mode, gate = row["source"], row["gate"]
        stem = gate + "-rotated"
        raw = (path/mode/(stem+".bin")).read_bytes()
        lag = (path/mode/(stem+"-bounds.bin")).read_bytes()
        m.check(limits[stem] == lag, "input")
        age = m.verify(raw, m.PHASE, m.SLOTS, lag)
        m.check(m.audit(age) == [int(row[k]) for k in m.FIELDS[2:10]], "service")
        front = tail = 1 << 40
        i = 0
        for tick, n in enumerate(m.SLOTS):
            used = m.CARRY[tick]
            for _ in range(n):
                g = m.s["at"](raw, i)
                i += 1
                if g != m.s["EMPTY"]:
                    offset = (tick - m.PHASE[g]) % 100
                    index = (tick - offset) // 100 % 90 * m.K + g
                    prep = offset - lag[index] + int(gate == "early")
                    front = min(front, prep * m.B + used)
                    tail = min(tail, (63-offset) * m.B - used - 596)
                used += 596
            m.check(used <= m.B, "overbooked")
        m.check((front,tail) == (int(row["head"]),int(row["tail"])), "price")
        print(mode, gate, "head", front, "tail", tail)


class ReserveTests(unittest.TestCase):
    def test_peak_constrained_limit(self):
        delay = dict(tables())["early-rotated"]
        self.assertEqual(m.early_limit(delay), 13896)
        rows = read("reserve-cycle.csv")
        self.assertEqual(len(rows), 4)
        for r in rows:
            gate = r["gate"]
            self.assertEqual(int(r["head"]),16 if gate=="original" else 13896)
            self.assertEqual(int(r["tail"]),1680)
            self.assertEqual(int(r["peak"]),356 if gate=="original" else 359)

    def test_cut_matches_independent_report(self):
        win = read("../../analysis/clock-margin.csv")
        for row in read("reserve-cuts.csv"):
            key = row["gate"],row["rejected_head"],row["rejected_tail"]
            found, = [r for r in win if (r["gate"],r["head_bytes"],r["tail_bytes"])==key]
            self.assertEqual((row["forced"],row["capacity"]),(found["forced"],found["capacity"]))
            self.assertEqual(int(found["optimal"]),105954 if row["gate"]=="original" else 104997)


if __name__ == "__main__":
    if len(sys.argv) in (2,3) and sys.argv[1] != "-v":
        report = "reserve-split.csv" if sys.argv[-1] == "--split" else "reserve-cycle.csv"
        audit(Path(sys.argv[1]), report)
        del sys.argv[1:]
    unittest.main()
