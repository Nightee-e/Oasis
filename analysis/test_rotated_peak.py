import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import balanced_calendar as b
import rotated_peak as peak


class Peak(unittest.TestCase):
    def test_two_gates_and_invalid_certificate(self):
        root = Path(b.s["HERE"])
        _,slots,phase,_ = b.s["p"]["J"]["pattern"](90,3)
        with (root/"shared-cuts.csv").open(encoding="ascii") as f:
            cuts = [[int(r[k]) for k in b.s["CUTS"][2:]] for r in csv.DictReader(f)
                    if (r["input"],r["bound"]) == ("early","rotated")]
        # The published proof uses all 25 groups, including the five at lag 48.
        with TemporaryDirectory() as tmp:
            for gate,folder,_ in b.s["p"]["prepare"](Path(tmp)):
                if gate=="defer":
                    continue
                delay = dict(b.s["bounds"]([(folder/f"lag-1-{i}.bin").read_bytes()
                                            for i in range(4)]))["rotated"]
                self.assertEqual(peak.lower(gate,phase,slots,delay,cuts),359 if gate=="early" else 356)
                if gate=="early":
                    with self.assertRaises(ValueError):
                        peak.lower(gate,phase,slots,delay,cuts+[[1235,40,198,140,58]])
                    altered = bytearray(delay)
                    altered[10*b.K+448] = 0
                    with self.assertRaises(ValueError):
                        peak.lower(gate,phase,slots,altered,cuts)


if __name__=="__main__":
    unittest.main()
