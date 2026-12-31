import unittest
from pathlib import Path
from runpy import run_path

import shared_port as p


class SharedPortTests(unittest.TestCase):
    def test_low_rate_positions_share_the_same_port(self):
        mac = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/room_ports.py"))
        for z in range(46):
            table = list(p.rows(z))
            self.assertEqual(tuple(row[1] for row in table),mac["quotas"](z))
            self.assertEqual(p.positions(table)[-1] is None,z>26)
        self.assertEqual(p.positions(list(p.rows(35)))[1:4],
                         (2442400016,2442400016,2440800016))
        with self.assertRaises(ValueError):
            list(p.rows(46))

    def test_independent_public_counts_and_deadlines(self):
        mac = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/sample_cuts.py"))
        for region, (depth,odd,_,_) in zip((0,2,1,100000,100010),p.CLASSES):
            for mode,period in (("T",40),("D",25)):
                for incoming in (False,True):
                    n,jobs = mac["setup"](mode,64,1,incoming,region)
                    rate,burst = p.public(depth,odd,period,incoming)
                    self.assertEqual(rate,sum(j.work for j in jobs)*1000//n)
                    if period==25:
                        for a in range(0,n,25):
                            self.assertEqual(burst,sum(j.work for j in jobs
                                             if j.release>=a+1 and j.deadline<=a+20))

    def test_every_phase_hits_forty_distinct_windows(self):
        # Times in ninths of ms. Integer ticks and midpoints cover all
        # changes of membership at integral boundaries.
        for phase in range(200):
            samples = range(phase,18000,200)
            for j in (0,1):
                for offset in (0,9*j):
                    hits = {t//450 for t in samples if
                            t%450+2*offset>=16*j and t%450+144<=360}
                    self.assertEqual(len(hits),40)

    def test_two_sides_and_group_rounding(self):
        rows = list(p.rows())
        self.assertEqual(rows[1],(847,719,595,306,352,200))
        self.assertEqual(p.positions(rows),
                         (6798400000,5788800016,4792000032,2480000016,2835200016,1619200016))
        self.assertEqual(sum(r[2] for r in p.CLASSES),500000)
        self.assertEqual(sum(r[3] for r in p.CLASSES),500000)


if __name__=="__main__":
    unittest.main()
