"""Independent checks of the 160-generation byte bounds."""
from fractions import Fraction
from pathlib import Path
import runpy
import unittest

api = runpy.run_path(str(Path(__file__).with_name("diamond_admission.py")))


class DiamondTests(unittest.TestCase):
    def test_order(self):
        order = api["ORDER"]
        for column in zip(*order):
            self.assertEqual(set(column), set("NSMD"))
        self.assertEqual(len({(a,b) for row in order for a,b in zip(row,row[1:])}), 12)

    def test_every_generation_and_lane_swap(self):
        for mode, copies in zip("NSMD", (0,180,200,320)):
            x, y = (api["schedule"](mode, first) for first in (0,1))
            self.assertEqual(sum(x[60]), copies)
            self.assertEqual(sum(map(sum, x.values())), 2*copies)
            self.assertEqual(x[61], y[62])
            self.assertEqual(x[62], y[61])
            self.assertEqual(sum(x[61]), copies//2)
            self.assertEqual(sum(x[63]), 0)
            self.assertEqual(x[60], [a+b for a,b in zip(x[61], x[62])])
            if copies:
                self.assertEqual(x[60].count(2), copies-160)
                self.assertGreaterEqual(min(x[60]), 1)

    def test_necessary_service_rate_by_prefix_sums(self):
        for mode in "NSMD":
            for counts in api["schedule"](mode, 0).values():
                prefix = [0]
                for count in counts:
                    prefix.append(prefix[-1]+count)
                bound, witness = api["strongest_cut"](counts)
                if bound:
                    i, j, size, ms = witness
                    self.assertEqual(size, (prefix[j+1]-prefix[i])*160)
                    self.assertEqual(bound, Fraction((size-4096)*1000,ms))
                for a in range(160):
                    for b in range(a+1,161):
                        need = (prefix[b]-prefix[a])*160-4096
                        self.assertLessEqual(need*40*bound.denominator, (b-a+1)*bound.numerator)

    def test_nonuniform_source_and_charge_tail(self):
        self.assertEqual(api["budget"](4000), 118784)
        self.assertEqual(api["budget"](4025), 119500)
        counts = api["schedule"]("M", 0)[60]
        value, witness = api["strongest_cut"](counts)
        self.assertGreater(value, Fraction((32000-4096)*1000,4025))
        self.assertEqual(witness, (1,156,31360,3925))


if __name__ == "__main__":
    unittest.main()
