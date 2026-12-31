from pathlib import Path
import csv
import subprocess
import tempfile
import unittest

import dual_check as d


class DualSlots(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"slots.exe"
            subprocess.run(["rustc","--edition=2021",str(Path(__file__).with_name("dual_slots.rs")),
                            "-o",str(path)],check=True)
            raw = subprocess.check_output([str(path)]).decode("ascii")
            alternate = subprocess.check_output([str(path),"--split-feedback"]).decode("ascii")
        cls.rows = list(csv.DictReader(raw.splitlines()))
        cls.split = list(csv.DictReader(alternate.splitlines()))

    def test_split_feedback_protects_the_same_samples(self):
        original,_ = d.verify(self.rows)
        masks,margin = d.verify(self.split)
        self.assertEqual((masks,margin),(original,3584))
        self.assertEqual(d.seam(self.split,masks),(75846560,305,1249))
        self.assertEqual(len(self.split),len(self.rows)+2)

    def test_schedule_and_switch(self):
        masks,margin = d.verify(self.rows)
        self.assertEqual(margin,3584)
        self.assertEqual(d.switches(masks),72216)
        self.assertEqual(d.seam(self.rows,masks),(77638560,305,1249))
        # Same-phase low slots need not preserve 34 across the seam.
        self.assertEqual((masks[306]>>34).bit_count()+
                         (masks[362]&((1<<34)-1)).bit_count(),33)
        masks[0] = 0
        with self.assertRaises(ValueError):
            d.switches(masks)

    def test_no_duplicate_late_or_wrong_matching(self):
        for i,key,v in ((0,"count",4999),(0,"start_ns",999999),(1,"start_ns",7399999),
                        (1,"cycle",1),(2,"id",0),(-1,"start_ns",1001000000-596*8+1)):
            rows = self.rows.copy()
            rows[i] = dict(rows[i],**{key:v})
            with self.subTest(i=i,key=key),self.assertRaises(ValueError):
                d.verify(rows)


if __name__=="__main__":
    unittest.main()
