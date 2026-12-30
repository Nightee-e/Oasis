"""Check both deadline clocks and parity with a delayed sender."""
from pathlib import Path
import runpy
import struct
import unittest

m = runpy.run_path(str(Path(__file__).with_name("frame_lanes.py")))


class Pairs(unittest.TestCase):
    def test_late_calls_and_dropped_packets(self):
        row = dict(trial=0,hz=60,lanes=2,failed=0,bad=0,duplicate=0)
        def item(i,t):
            call = t+(9_000_000 if i%1250==0 else 1)
            return struct.pack("<QQQ",call,call+1,call+2 if i!=1 else 0)
        raw = b"".join(item(i,t) for i,(t,*_) in enumerate(m["tables"](60)[0]))
        r = m["compute"](row,raw)
        self.assertEqual((r["received"],r["by_call"],r["by_plan"]),(74999,74999,74939))
        self.assertEqual((r["late_call"],r["late"],r["worst"],r["streak"]),(60,74939,0,60))
        self.assertEqual((r["even"],r["odd"]),(37440,37499))
        with self.assertRaises(ValueError):
            m["compute"](row,raw[:-24])


if __name__=="__main__":
    unittest.main()
