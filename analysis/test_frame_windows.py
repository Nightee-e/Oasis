"""Independent checks for the rotation across the one-second seam."""
from pathlib import Path
import runpy
import struct
import tempfile
import unittest

m = runpy.run_path(str(Path(__file__).with_name("frame_windows.py")))


class Rotation(unittest.TestCase):
    def test_rotation_and_one_more(self):
        for hz in (60,90):
            original,late,shift = m["tables"](hz)
            self.assertGreater(shift,0)
            n = len(original)
            origins = [x[0] for x in original]
            self.assertEqual(len(set(origins)),100*hz)
            self.assertEqual([x[0] for x in late],origins)
            self.assertEqual(sorted(start%(10**9*d) for _,start,_,d in late),
                             sorted(start%(10**9*d) for _,start,_,d in original))
            self.assertTrue(any(original[(k+shift+1)%n][2] +
                                ((k+shift+1)//n)*10**9*d > (t+8_000_000)*d
                                for k,(t,_,_,d) in enumerate(original)))
            for (t,start,_,d),(_,a,b,den) in zip(original,late):
                self.assertEqual(d,den)
                self.assertTrue(start<=a<b<=(t+8_000_000)*d)
                self.assertEqual(b-a,557*1_000_000)

    def test_price_uses_both_rates(self):
        self.assertEqual(m["charge"](),557)

    def test_missing_one_receipt_cannot_zero_all_counts(self):
        early,_,_ = m["tables"](60)
        with tempfile.TemporaryDirectory() as folder:
            raw = b''.join(struct.pack("<QQQ",t,t,t+1 if i else 0)
                           for i,(t,*_) in enumerate(early))
            (Path(folder)/"0-60-50.bin").write_bytes(raw)
            result = m["replay"](Path(folder),dict(trial=0,hz=60))
        self.assertEqual(result[-5:],[74999,59,74999,59,1])


if __name__=="__main__":
    unittest.main()
