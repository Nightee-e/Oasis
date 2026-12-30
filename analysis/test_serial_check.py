from pathlib import Path
import unittest

import serial_check as s


class Pipeline(unittest.TestCase):
    def test_missing_repeated_or_mispriced(self):
        rows = s.read(Path(__file__).with_name("serial-windows.csv"))
        s.verify(rows)
        for bad in (rows[:-1], rows[1:]+[rows[1]]):
            with self.assertRaises(ValueError):
                s.verify(bad)
        for key in ("in_time","passed","selected","absent","out_failed","late","lost"):
            with self.assertRaises(ValueError):
                s.verify([dict(rows[0], **{key:rows[0][key]+1}), *rows[1:]])

    def test_expiry_and_quality(self):
        rows = s.read(Path(__file__).with_name("expiry-windows.csv"))
        s.verify(rows)
        for edit in (dict(expired=1,skipped=2), dict(groups79=1251),
                     dict(floor=90,groups79=0), dict(slack500=450001), dict(run=-1)):
            with self.assertRaises(ValueError):
                s.verify([dict(rows[0], **edit), *rows[1:]])


if __name__=="__main__":
    unittest.main()
