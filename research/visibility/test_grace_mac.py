import unittest

import grace_mac as g


class GraceTests(unittest.TestCase):
    def setUp(self):
        self.rows = g.base["read"](g.HERE/"grace-mac.csv",g.FIELDS)

    def test_pair_totals(self):
        low,wide = [dict(zip(g.OUTPUT,row)) for row in g.summary(self.rows)]
        self.assertEqual(low["candidates"],7200000)
        self.assertEqual(wide["selected"],low["selected"])
        self.assertEqual(low["delayed"],0)
        self.assertLessEqual(wide["delayed7"],wide["delayed8"])
        self.assertLessEqual(wide["both_better"],min(wide["more7"],wide["more8"]))

    def test_wrong_mode(self):
        self.rows[0]["wide"] ^= 1
        with self.assertRaisesRegex(ValueError,"order"):
            g.pairs(self.rows)

    def test_delay_splits(self):
        wide = next(r for r in self.rows if r["wide"])
        wide["delayed7"] = wide["delayed8"]+1
        with self.assertRaisesRegex(ValueError,"delayed"):
            g.pairs(self.rows)

    def test_count_after_tight(self):
        wide = next(r for r in self.rows if r["wide"] and r["delayed"]>0)
        wide["delayed"] = wide["passed"]
        wide["delayed7"] = wide["seven"]
        wide["delayed8"] = wide["in_time"]
        wide["tight"] = 1
        with self.assertRaisesRegex(ValueError,"early call"):
            g.pairs(self.rows)


if __name__=="__main__":
    unittest.main()
