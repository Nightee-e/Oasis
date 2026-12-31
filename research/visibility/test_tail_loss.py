"""Check the rolling-loss formula against exhaustive deletions and stored schedules."""
from itertools import combinations
from pathlib import Path
import csv
import unittest

import tail_loss as m


def read(name):
    with (Path(__file__).parent/name).open(encoding="ascii",newline="") as f:
        return list(csv.DictReader(f))


class LossTests(unittest.TestCase):
    def test_exhaustive(self):
        for jobs in ([0,5,10,68,87,89],[1,2,3,13,42],[55]):
            row = [(j,(j%61+10)*m.B) for j in jobs]
            for lost in range(len(row)):
                run = peak = gap = 0
                for kept in combinations(row,len(row)-lost):
                    for (a,x),(b,y) in zip(kept,kept[1:]+kept[:1]):
                        delta = (b-a)%90 or 90
                        run = max(run,delta-1)
                        peak = max(peak,delta*100*m.B+y)
                        gap = max(gap,delta*100*m.B+y-x)
                found,p,g = m.horizon(row,lost)
                self.assertEqual((found[0],p,g),(run,peak,gap))
            with self.assertRaisesRegex(ValueError,"loss budget"):
                m.horizon(row,len(row))

    def test_unlimited_drops_not_assumed(self):
        row = [(j,10*m.B) for j in range(90)]
        self.assertEqual(m.horizon(row,89)[0][0],89)
        self.assertEqual(m.horizon(row,0)[0][0],0)

    def test_same_no_loss_costs(self):
        source = {(r["gate"],r["us"]):r for r in read("tail-service.csv")
                  if r["service"]=="spread"}
        report = read("tail-loss.csv")
        self.assertEqual(len(report),56)
        for r in report:
            old = source[r["gate"],r["us"]]
            self.assertEqual(int(r["floor"]),int(old["minimum"])-int(r["lost"]))
            self.assertEqual(int(r["groups_below79"])>0,int(r["floor"])<79)
            self.assertLessEqual(int(r["peak_bytes"]),int(r["deadline_peak_bytes"]))
            self.assertEqual((int(r["next"])-int(r["previous"])-1)%90,int(r["run"]))
            if r["lost"]=="0":
                for k in ("run","peak_bytes","gap_bytes"):
                    self.assertEqual(r[k],old[k])


if __name__=="__main__":
    unittest.main()
