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

    def test_alternating_25_hz(self):
        # Alternate disjoint sets of 5,000 colours every 20 ms.
        for guard in (0, 1):
            row = m["generate"](6, guard, 50, 25000, 327, 5000)
            m["verify"](row)
            phases = [t for t,n in enumerate(row["samples"]) for _ in range(n)]
            phases += [t+100 for t in phases]
            first = row["first"]
            for tick,n in enumerate(row["slots"]):
                for index in range(first, first+n):
                    release = (index//10000)*200 + phases[index%10000]
                    self.assertTrue(release <= tick < release + (8-guard)*5)
                first += n
            self.assertEqual(first-row["first"], 25*10000)

    def test_ninety_two_windows(self):
        # T64, J=1. Two intervals cover at least 20 samples of every phase.
        batches = runpy.run_path(str(HERE/"regional_clock.py"))["batches"]
        coverage = [0]*100  # constant within each half-open ninth of a ms
        capacities = []
        for start,end in ((963,1062), (443,582)):
            fixed = sum(size for at,d,size,p in batches(1,0,False,40,64)
                        for t in range(at+14*(p == 500), end, p)
                        if start <= t+1 and t+d <= end)
            capacities.append(((end-start)*125000-fixed)//75)
            for tick in range(9*(start-1),9*(end-8)):
                coverage[tick%100] += 1
        self.assertEqual(capacities, [81313,118083])
        self.assertEqual(min(coverage), 20)
        self.assertLess(sum(capacities), min(coverage)*10000)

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
