import unittest
from pathlib import Path
from runpy import run_path

tool = run_path(str(Path(__file__).with_name("serial_pairs.py")))


class SerialTest(unittest.TestCase):
    def setUp(self):
        self.rows = tool["read"](Path(__file__).with_name("serial-mac.csv"))

    def summary(self):
        return list(tool["summarize"](self.rows))

    def test_all_conditions(self):
        summary = self.summary()
        self.assertEqual(len(summary), 8)
        self.assertEqual(sum(x[3] for x in summary), 14400000)
        self.assertTrue(all(len(x)==len(tool["OUTPUT"]) for x in summary))

    def test_keys(self):
        self.rows.pop()
        with self.assertRaisesRegex(ValueError,"incomplete"):
            self.summary()
        self.rows.append(self.rows[0])
        with self.assertRaisesRegex(ValueError,"run key"):
            self.summary()

    def test_inconsistent_counts(self):
        r = self.rows[0]
        for k,v in (("passed",r["passed"]+1), ("lost",r["lost"]+1),
                    ("floor",90), ("min",360), ("run",360),
                    ("slack500",450000), ("absent",450000), ("groups79",1251)):
            with self.subTest(k=k):
                old = r[k]
                r[k] = v
                with self.assertRaises(ValueError):
                    self.summary()
                r[k] = old


class ExpiryTest(unittest.TestCase):
    def setUp(self):
        self.expiry = run_path(str(Path(__file__).with_name("expiry_pairs.py")))
        self.data = tool["read"](Path(__file__).with_name("expiry-mac.csv"),self.expiry["FIELDS"])

    def test_pairing(self):
        results = list(self.expiry["summarize"](self.data[::-1]))
        self.assertEqual(len(results),4)
        for a,b in (results[:2],results[2:]):
            self.assertEqual(a[-3],-b[-3])
            self.assertEqual(a[-1],-b[-2])
            self.assertEqual(sum(a[-6:-3]),8)

    def test_skip(self):
        self.data[0]["skipped"] += 1
        with self.assertRaisesRegex(ValueError,"skip"):
            list(self.expiry["summarize"](self.data))


if __name__ == "__main__":
    unittest.main()
