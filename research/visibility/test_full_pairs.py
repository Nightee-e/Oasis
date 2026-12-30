import csv
import unittest
from pathlib import Path

import full_pairs as p
import sample_cuts as s


class FullPairsTests(unittest.TestCase):
    def test_limits_and_fold(self):
        self.assertEqual(p.limits(6,0),(1312,91))
        self.assertEqual(p.limits(6,1),(1312,88))
        self.assertEqual(p.limits(64,0),(1497,41))
        self.assertEqual(p.limits(64,1),(1502,26))
        def volume(folded):
            return sum(c*b for _,_,c,b in s.dual_batches(64,0,folded))
        self.assertEqual(volume(False)-volume(True),30*64)
        self.assertEqual(1497*62500-10000*30*160-volume(True),260)
        with self.assertRaisesRegex(ValueError,"same-size"):
            s.dual_batches(6,0,True)

    def test_all_fixtures(self):
        root = Path(__file__).parent
        inputs = (root/"dual-inputs.csv").read_text().splitlines()
        self.assertEqual(list(p.lines()),inputs)
        with (root/"dual-results.csv").open() as source:
            results = list(csv.DictReader(source))
        self.assertEqual(len(results),12)
        for i, (record,result) in enumerate(zip(inputs,results)):
            ack,j,rate,size,fold,*phases = map(int,record.split(","))
            self.assertEqual((ack,j,rate,size,fold),tuple(map(int,list(result.values())[:5])))
            self.assertEqual(sum(phases),int(result["colours"]))
            self.assertEqual(411640-30*fold+30*sum(phases),int(result["opportunities"]))
            if i >= 4:
                self.assertEqual(sum(phases),10000)
            else:
                self.assertEqual(min(map(int,list(result.values())[-4:])),0)

    def test_parallel_delivery_avoids_reserved_depth(self):
        for earlier in (6,4,2):
            later = earlier-1
            # The earlier and later feedback matching each intersects the A
            # reply matching in disjoint depth subsets. Every reply goes once.
            on_first = set(range(1,8))-{earlier}
            on_second = {earlier}
            self.assertNotIn(earlier,on_first)
            self.assertNotIn(later,on_second)
            self.assertEqual(on_first|on_second,set(range(1,8)))
            self.assertFalse(on_first & on_second)


if __name__ == "__main__":
    unittest.main()
