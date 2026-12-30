from pathlib import Path
import unittest

import tail_pairs as p


class Tail(unittest.TestCase):
    def test_counts_and_pairing(self):
        rows = p.read(Path(__file__).with_name("tail-windows.csv"))
        self.assertEqual(len(p.audit(rows)),16)
        for r in (rows[1:], rows[::-1], [rows[0],rows[0],*rows[2:]]):
            with self.assertRaises(ValueError):
                p.audit(r)

    def test_stricter_deadline_is_nested(self):
        rows = p.read(Path(__file__).with_name("tail-windows.csv"))
        for field in ("seven","groups7","floor7","min7"):
            with self.assertRaises(ValueError):
                p.audit([dict(rows[0],**{field:450001}),*rows[1:]])

    def test_only_additions_cannot_explain_the_gain(self):
        self.assertEqual(p.shared_gain(100,140,3),28)
        self.assertEqual(p.shared_gain(100,108,3),0)

    def test_delayed_release_subset(self):
        rows = p.read(Path(__file__).with_name("grace-windows.csv"))
        for bad in (dict(delayed=1),dict(delayed7=1),dict(delayed8=1)):
            with self.assertRaises(ValueError):
                p.audit([dict(rows[0],**bad),*rows[1:]])

    def test_grace_uses_one_plan(self):
        pairs = p.audit(p.read(Path(__file__).with_name("grace-windows.csv")))
        for pair in pairs.values():
            self.assertEqual(pair[0]["selected"],pair[1]["selected"])
            self.assertEqual(pair[0]["delayed"],0)


if __name__=="__main__":
    unittest.main()
