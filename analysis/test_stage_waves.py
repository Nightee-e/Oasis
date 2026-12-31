"""Check every supported handoff horizon, including concrete seat replays."""
import csv
from collections import Counter
from pathlib import Path
import sys
import unittest
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from check_stage_waves import verify,load,exclude_next,PRICE
from stage_waves import TICKS,waves,observations,fixed_peer


def read(file):
    with (HERE/file).open(encoding="ascii") as f:
        return list(csv.reader(f))[1:]


class Waves(unittest.TestCase):
    def test_all_horizons(self):
        rates=observations("all-kib")
        emitted=[]
        last=0
        for w in range(1,129):
            row,seats=waves(w,rates)
            self.assertGreaterEqual(row[2],last)
            last=row[2]
            self.assertEqual(len(seats),row[3])
            steady,peak=verify(seats,w)
            self.assertTrue(exclude_next(len(seats),w,row[-1]),row)
            self.assertEqual(steady+row[4],12750)
            self.assertLessEqual(peak,row[4])
            if w in TICKS:
                emitted.append(list(map(str,row)))
        self.assertEqual(emitted,read("stage-waves.csv"))

    def test_same_peer(self):
        rates=observations("all-kib")
        emitted=[]
        for rate in (56,68,80):
            for mode in ("T","D"):
                row=fixed_peer(mode,rate,rates)
                self.assertEqual(row[2],1)
                self.assertEqual(row[3],int(rate>=24+2*PRICE[mode]))
                deficit=(24+2*PRICE[mode]-rate)*1024
                if deficit>0:
                    self.assertEqual(row[-2],deficit-2048)
                    self.assertLessEqual(row[-1]*deficit,2048*10**9)
                    self.assertGreater((row[-1]+1)*deficit,2048*10**9)
                emitted.append(list(map(str,row)))
        self.assertEqual(emitted,read("stage-peer.csv"))

    def test_every_transition(self):
        seats=load(HERE/"stage-seats-4.csv")
        verify(seats,4)
        self.assertEqual(len(seats),554)
        for f in range(5):
            for phase in range(5):
                live=[]
                for _,mode,p,h,b,j,w in seats:
                    if p==f and w<=phase:
                        live.append((b,j,mode))
                    if p!=f or w>=phase:
                        live.append((p,h,mode))
                self.assertEqual(len(live),len({(p,i) for p,i,_ in live}))
                cost=Counter()
                for p,_,m in live:
                    cost[p]+=PRICE[m]
                self.assertLessEqual(max(cost.values()),3750)
                self.assertLessEqual(sum(cost.values()),12750)
                if phase==4:
                    self.assertEqual(len(live),554)
                    self.assertEqual(cost[f],0)

    def test_corrupt_plan(self):
        seats=load(HERE/"stage-seats-4.csv")
        i,m,p,h,b,j,w=seats[0]
        for bad in ((i,m,p,h,p,j,w),(i,m,p,h,b,200,w),(i,m,p,h,b,j,4),
                    (i,m,p,h,seats[1][2],seats[1][3],w)):
            with self.assertRaises(ValueError):
                verify([bad]+seats[1:],4)
        with self.assertRaisesRegex(ValueError,"shared trunk"):
            verify([r[:-1]+(0,) for r in seats],4)


if __name__=="__main__":
    unittest.main()
