import unittest
from contextlib import redirect_stdout
from io import StringIO

import wake_audit as wake


class WakeTests(unittest.TestCase):
    def test_wake_records(self):
        with redirect_stdout(StringIO()):
            g, w = wake.report("guard"), wake.report("wait")
        self.assertEqual(g[35,None]["no_call"],117)
        self.assertEqual(w[35,0]["on_time"],785)
        self.assertEqual(w[35,0]["none_started"],64)
        self.assertEqual(w[35,0]["lost_downstream"],63)
        self.assertEqual(w[35,1]["on_time"],912)
        self.assertEqual(w[35,1]["no_call"],0)
        self.assertEqual(w[35,1]["over4frames"],0)
        with redirect_stdout(StringIO()):
            mac = wake.report("mac")
        for key in ((0,0), (0,1), (35,0), (35,1)):
            self.assertEqual(mac[key]["on_time"], 912)
            self.assertEqual(mac[key]["planned_absence"], 48)
            self.assertEqual(mac[key]["no_call"], 0)
            self.assertEqual(mac[key]["after250"], 106)
            self.assertEqual(mac[key]["over4frames"], 0)

    def test_bad_records(self):
        r = wake.load("mac")[0]
        r["first_hop_ns"][8][0] = [None, None, None]
        with self.assertRaisesRegex(ValueError, "delivery without call"):
            wake.trace(r)
        r = wake.load("wait")[0]
        r["writes"][0] = 1
        with self.assertRaisesRegex(ValueError, "write before data or target"):
            wake.trace(r)


if __name__ == "__main__":
    unittest.main()
