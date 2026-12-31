from pathlib import Path
import unittest

import nested_pairs as n


class Triples(unittest.TestCase):
    def setUp(self):
        self.rows = n.read(Path(__file__).with_name("nested-windows.csv"))

    def test_guard_uses_two_full_plans(self):
        rows = n.read(Path(__file__).with_name("guard-windows.csv"))
        pairs = n.audit(rows)
        self.assertEqual(len(pairs),12)
        for pair in pairs.values():
            self.assertEqual(pair[0]["optional"],pair[1]["optional"])
            self.assertEqual(pair[1]["pushed"],0)
        for bad in (dict(pushed=1),dict(admitted_extra=2745),dict(past_gate=2),
                    dict(sum_ns=10),dict(gain8=450001),dict(extra7=1)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                n.audit([rows[0],dict(rows[1],**bad),*rows[2:]])
        for bad in (dict(pushed_ready=450001),dict(max_ns=111113),
                    dict(risks=2745),dict(admitted_extra=0,extra8=1)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                n.audit([dict(rows[0],**bad),*rows[1:]])
        with self.assertRaises(ValueError):
            n.audit(rows[::-1])

    def test_guard_total_compares_extra_on_both_sides(self):
        # Five more mandatory deliveries but six fewer optional deliveries.
        old = dict(main8=100,extra8=10)
        new = dict(main8=105,extra8=4)
        self.assertEqual(n.delivery_delta(old,new),-1)
        self.assertEqual(n.delivery_delta(new,old),1)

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
