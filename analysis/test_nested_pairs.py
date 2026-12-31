from pathlib import Path
import unittest

import nested_pairs as n


class Triples(unittest.TestCase):
    def setUp(self):
        self.rows = n.read(Path(__file__).with_name("nested-windows.csv"))

    def test_reference_can_run_last(self):
        triples = n.audit(self.rows)
        self.assertEqual(len(triples),12)
        self.assertEqual([x["mode"] for x in self.rows[6:9]],[2,1,0])
        self.assertEqual(triples[1,1][0],self.rows[8])
        for invalid in (self.rows[:-1],self.rows[::-1],self.rows[3:]+self.rows[:3]):
            with self.assertRaises(ValueError):
                n.audit(invalid)

    def test_inconsistent_counters(self):
        for bad in (dict(required=429719),dict(optional=1),dict(groups7=1251),
                    dict(gain8=1,drop8=1),dict(extra244=1),dict(total246=91),
                    dict(missed_gate=450001),dict(main244=321)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                n.audit([dict(self.rows[0],**bad),*self.rows[1:]])

    def test_equal_net_can_still_be_impossible(self):
        r = self.rows[1]
        for bad in (dict(gain8=r["gain8"]+1,drop8=r["drop8"]+1+450000),
                    dict(gain_groups=r["gain_groups"]+1251,drop_groups=r["drop_groups"]+1251),
                    dict(gain7=r["gain7"]+1),dict(total_groups=r["groups8"]-1),
                    dict(extra246=5),dict(extra7=r["extra8"]+1)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                n.audit([self.rows[0],dict(r,**bad),*self.rows[2:]])


if __name__=="__main__":
    unittest.main()
