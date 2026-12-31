import csv
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common_35 as model
from phase_switch import compare, receive, windows


class Common35(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        priority,cls.phase = model.build(1)
        cls.plans = model.construct(priority,cls.phase)

    def test_one_full_second(self):
        table = list(model.report(self.plans,self.phase))
        self.assertEqual(len(table),8)
        with Path(__file__).with_name("common-35.csv").open() as source:
            self.assertEqual(list(csv.reader(source))[1:], [list(map(str,row)) for row in table])
        self.assertEqual(compare(self.plans),(43750,2900,9600,550))

    def test_every_boundary(self):
        self.assertEqual(sorted(z for a,b,z in windows(self.plans,35)),[35]*8+[45])
        # Any subset of bonus grants includes exactly the same protected rows.
        base = set(self.plans[-1])
        for plan in self.plans:
            self.assertTrue(base.issubset(plan))
        # An extra loss beyond the allowance is sufficient to break the floor.
        one = [r for r in base if r[1]=="pose" and r[2]==1249]
        self.assertEqual(len(one)-2,33)

    def test_each_erasure(self):
        sequences = [[] for _ in range(1250)]
        for t,k,g,_,size,at,_ in self.plans[1]:
            if k=="pose":
                sequences[g].append((at//100000000,t//9+8*size))
        # Closing each individual hole checks all 56250 possible erased identities.
        largest = longest = 0
        for seq in sequences:
            self.assertEqual(len(seq),45)
            for i in range(len(seq)):
                a,t = seq[i-1]
                b,u = seq[(i+1)%len(seq)]
                largest = max(largest,(u-t)%1000000000)
                longest = max(longest,(b-a)%90-1)
        self.assertEqual((longest,largest),(6,82321312))

    def test_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)/"generated"
            model.export(self.plans,self.phase,dest)
            tables, shifts = receive(dest)
            self.assertEqual(tables,list(self.plans))
            self.assertEqual(shifts,self.phase)


if __name__=="__main__":
    unittest.main()
