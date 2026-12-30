import csv
from fractions import Fraction
from pathlib import Path
import unittest

import ninety as n


class TestNinety(unittest.TestCase):
    def test_witnesses_and_billed_bytes(self):
        self.assertEqual(n.cuts(64,0),(Fraction(976672,875),Fraction(3222,125)))
        self.assertEqual(n.cuts(64,1),(Fraction(544448,475),Fraction(3319,250)))
        for delay in (0,1):
            rate,limit = n.cuts(6,delay)
            self.assertEqual(rate,Fraction(9*(7318640+80000*48),(872-9*delay)*125))
            self.assertEqual(limit,Fraction((120-delay)*125000-9012300,100000))

    def test_calendar_summaries(self):
        root = Path(__file__).parent
        inputs = (root/"ninety-inputs.csv").read_text().splitlines()
        with (root/"ninety-results.csv").open() as source:
            outputs = list(csv.DictReader(source))
        self.assertEqual((len(inputs),len(outputs)),(8,8))
        for record,row in zip(inputs,outputs):
            fee,j,rate,size,spread,*counts = map(int,record.split(","))
            self.assertEqual(list(map(int,list(row.values())[:5])),[fee,j,rate,size,spread])
            self.assertEqual((len(counts),sum(counts)),(100,10000))
            self.assertEqual(int(row["opportunities"]),861640)
            lo,hi = n.cuts(fee,j)
            if rate == 1000:
                self.assertEqual(size,int(hi))
            else:
                self.assertEqual((rate,size),(-(-lo//1),48))
            if spread:
                self.assertLessEqual(max(counts)*size*9,125*rate)


if __name__ == "__main__":
    unittest.main()
