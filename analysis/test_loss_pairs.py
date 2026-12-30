from pathlib import Path
import unittest

import loss_pairs as p


class Loss(unittest.TestCase):
    def setUp(self):
        self.rows = p.read(Path(__file__).with_name("loss-windows.csv"))

    def test_order_and_trials(self):
        self.assertEqual(len(p.audit(self.rows)),16)
        for rows in (self.rows[::-1],self.rows[1:],self.rows[:1]+self.rows[:-1]):
            with self.assertRaises(ValueError):
                p.audit(rows)

    def test_bad_accounting(self):
        r = self.rows[0]
        for bad in (dict(w_first=271),dict(w_group=1250),dict(w_timely=r["floor"]+1),
                    dict(w_failed=91),dict(selected79=1249),dict(sent79=r["gate79"]+1),
                    dict(final79=r["groups79"]+1),dict(groups7=1251),
                    dict(w_skipped=1,w_unselected=r["w_unselected"]-1)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                p.audit([dict(r,**bad),*self.rows[1:]])

    def test_cannot_swap_booking_counts(self):
        with self.assertRaises(ValueError):
            p.audit([dict(self.rows[0],selected=self.rows[1]["selected"]),*self.rows[1:]])

    def test_worst_group_must_match_the_calendar(self):
        r = self.rows[0]
        table = {r["w_group"]:90-r["w_unselected"]}
        p.verify_booking(r,table)
        with self.assertRaises(ValueError):
            p.verify_booking(dict(r,w_unselected=r["w_unselected"]+1),table)


if __name__=="__main__":
    unittest.main()
