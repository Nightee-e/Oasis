from pathlib import Path
import unittest

import progress_pairs as p


class ProgressTests(unittest.TestCase):
    def test_separate_elapsed_bounds_and_censored_edges(self):
        p.interval(1,11_111_111)
        p.interval(91,1_012_000_000)
        for frames,ns in ((1,0),(0,1),(1,19_111_112),(2,14_222_222)):
            with self.assertRaises(ValueError):
                p.interval(frames,ns)

    def test_observations_and_bad_counts(self):
        for kind in ("full","access"):
            path = Path(__file__).with_name("progress-"+kind+"-windows.csv")
            rows = p.read(path)
            self.assertEqual(len(p.audit(rows)),12)
            off,on = rows[:2]
            for field in ("partial","w_timely","source_failed","w_packed_late","pack_gap_ns",
                          "miss_first","miss_len","miss_span_ns","miss_timely","gap_after",
                          "gap_ns","after_pack","miss_after_pack"):
                with self.subTest(kind=kind,field=field),self.assertRaises(ValueError):
                    p.audit([dict(off,**{field:10**12}),on,*rows[2:]])
            for field in ("packed_late","miss_packed_late","w_after_pack"):
                with self.subTest(field=field),self.assertRaises(ValueError):
                    p.audit([off,dict(on,**{field:on[field]+1}),*rows[2:]])


if __name__=="__main__":
    unittest.main()
