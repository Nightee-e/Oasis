"""Negative controls for period accounting and bidirectional delivery."""
from pathlib import Path
import runpy
import unittest

root = Path(__file__).resolve().parent
m = runpy.run_path(str(root/"stream_check.py"))


class StreamChecks(unittest.TestCase):
    def test_wire_and_directions(self):
        for hz in (60,90):
            n = 8*hz//5
            bins = [5]+[300]*n+[7]
            total = sum(bins)
            row = dict(hz=hz,meter=[[total,0,0]]*2+[[0,0,0]]*7,
                       wire=dict(bins=[bins,bins.copy()],sizes=[[[5,1],[7,1],[300,n]]]*2))
            m["wire"](row)
            row["wire"]["bins"][1][-1] -= 1
            with self.assertRaises(AssertionError):
                m["wire"](row)
            row["wire"]["bins"][1][-1] += 1
            row["wire"]["sizes"][0][2][1] += 1
            with self.assertRaises(AssertionError):
                m["wire"](row)

    def test_90_hz_is_not_a_60_hz_trace(self):
        row = dict(hz=90,case=1,span_ns=2*10**9,meter=[[0,0,0]]*9)
        row["events"] = [[i*10**9//90,None,None] for i in range(144) for _ in range(2)]
        self.assertEqual(m["inspect"](row)[0]["offered"],2304)
        row["events"][2][0] -= 1
        with self.assertRaises(AssertionError):
            m["inspect"](row)


if __name__ == "__main__":
    unittest.main()
