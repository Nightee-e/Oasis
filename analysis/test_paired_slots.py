"""Independent small-cycle checks and negative controls for the paired T schedules."""
from copy import deepcopy
import itertools
import json
from pathlib import Path
import runpy
import unittest

HERE = Path(__file__).resolve().parent
m = runpy.run_path(str(HERE/"paired_slots.py"))


class CalendarTests(unittest.TestCase):
    def test_cyclic_constraints(self):
        # A tiny repeated instance with a two-tick deadline and an edge across wrap.
        for caps in itertools.product(range(3), repeat=4):
            for skip in (1, 2, 3):
                edges = [(i, 1, n) for i,n in enumerate(caps)] + [(3, 2, skip)]
                repeated = [(i+j,w,n) for j in range(0,100,4) for i,w,n in edges]
                result = m["solve"](100, repeated, 2, 100, 1)
                feasible = [x for x in itertools.product((0,1), repeat=4)
                            if all(0 <= w+x[i]-x[(i+w)%4] <= n for i,w,n in edges)]
                self.assertEqual(result is not None, bool(feasible))
                if result:
                    self.assertIn(tuple(i-result[0][i] for i in range(4)), feasible)

    def test_release_peak_and_capacity(self):
        edges = [(i,1,2*(i%2 == 0)) for i in range(100)]
        self.assertIsNone(m["solve"](100, edges, 1, 100, 1))
        self.assertIsNotNone(m["solve"](100, edges, 1, 100, 2))
        self.assertIsNotNone(m["solve"](100, edges, 2, 100, 1))
        self.assertIsNone(m["solve"](100, edges, 2, 101, 2))

    def test_edf_wrap(self):
        jobs = [(3,2,1), (3,1,2)]
        self.assertEqual(m["replay"]([1,0,0,2], jobs), 3)
        with self.assertRaises(AssertionError):
            m["replay"]([0,1,0,2], jobs)

    def test_matchings(self):
        for ack, guard in itertools.product((6,64),(0,1)):
            high, tails, stops = m["work"](ack,guard,60)
            self.assertEqual(sum(high), (40*160+60*ack)*25+280*64)
            self.assertIn(5999, stops)
            for parity,jobs in enumerate(tails):
                count = sum(n for _,_,n in jobs)
                expected = (134090,133202) if ack == 6 else (179265,178377)
                self.assertEqual(count, expected[parity])

    def test_fixtures_and_limits(self):
        rows = list(map(json.loads, (HERE/"paired-slots.jsonl").read_text().splitlines()))
        self.assertEqual(len(rows), 20)
        for setting,row in zip(m["settings"](),rows):
            self.assertEqual(row, m["generate"](*setting))
            m["verify"](row)
            # Independent long-run demand at the physical port of region 2.
            fixed = 10010*(160+row["ack"])*25
            fixed += 11120*64*2
            self.assertLessEqual(fixed + row["size"]*row["hz"]*row["k"], row["budget"]*100*row["hz"])
            if row["size"] < 160 and row["hz"] == 60:
                self.assertGreater(fixed+(row["size"]+1)*600000,125_000_000)
            if row["hz"] == 90 and row["budget"] == 13888:
                self.assertGreater(fixed+(row["size"]+2)*900000,125_000_000)
        for key, change in (("first",1), ("first",-10000), ("budget", -1200)):
            bad = deepcopy(rows[0])
            bad[key] += change
            with self.assertRaises(AssertionError):
                m["verify"](bad)
        bad = deepcopy(rows[0])
        bad["slots"][0],bad["slots"][1] = -1,bad["slots"][1]+bad["slots"][0]+1
        with self.assertRaises(AssertionError):
            m["verify"](bad)


if __name__ == "__main__":
    unittest.main()
