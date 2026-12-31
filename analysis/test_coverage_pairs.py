import unittest
from pathlib import Path

import coverage_pairs as c


class Coverage(unittest.TestCase):
    def setUp(self):
        self.rows = c.read(Path(__file__).with_name("coverage-windows.csv"))

    def test_both_modes_guarded_and_balanced(self):
        pairs = c.audit(self.rows)
        self.assertEqual(len(pairs),12)
        for p in pairs.values():
            self.assertEqual(p[0]["required"],p[1]["required"])
            self.assertEqual(p[0]["usable"],p[1]["usable"])
        for rows in (self.rows[:-1],self.rows[::-1]):
            with self.assertRaises(ValueError):
                c.audit(rows)

    def test_bad_coverage_or_timing(self):
        for bad in (dict(steady=332),dict(possible=1325),dict(usable=2401),
                    dict(input_cover=1325),dict(covered=0,s0=1),dict(alt_steady=342),
                    dict(over192=450000),dict(max_wait_ns=111113),dict(w_group=1250),
                    dict(w_first=271),dict(w_timely=91),dict(extra246=1),
                    dict(pushed=1,sum_ns=1,max_ns=1)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                c.audit([dict(self.rows[0],**bad),*self.rows[1:]])

    def test_renaming_slots_does_not_create_new_receipts(self):
        r=self.rows[1]
        for bad in (dict(alternate=r["extra8"]+1),dict(gain_slot=r["gain_slot"]+1),
                    dict(drop_cover=r["drop_cover"]+1),dict(gain_cover=r["gain_cover"]+5001,
                                                            drop_cover=r["drop_cover"]+5001)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                c.audit([self.rows[0],dict(r,**bad),*self.rows[2:]])

    def test_partial_grants_are_paired_only_on_shared_positions(self):
        rows = c.read(Path(__file__).with_name("access-windows.csv"))
        self.assertEqual(len(c.audit(rows)),12)
        for bad in (dict(only=0),dict(only_usable=29),dict(only_ok=29),dict(extra246=1),
                    dict(common_ok=773),dict(common_coverage=665),
                    dict(common_steady=167),dict(alt_steady=167),dict(alternate=665)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                c.audit([dict(rows[0],**bad),*rows[1:]])

    def test_kept_measurements_require_their_own_position_counts(self):
        for name in ("full","access"):
            rows = c.read(Path(__file__).with_name("kept-"+name+"-windows.csv"))
            self.assertEqual(len(c.audit(rows,kept=True)),12)
            with self.assertRaises(ValueError):
                c.audit(rows)
            for key in (("only","only_usable","common_ok") if name=="access"
                        else ("possible","usable","extra246")):
                with self.subTest(key=key),self.assertRaises(ValueError):
                    c.audit([rows[0],dict(rows[1],**{key:9999}),*rows[2:]],kept=True)
        with self.assertRaises(ValueError):
            c.audit(self.rows,kept=True)


if __name__=="__main__":
    unittest.main()
