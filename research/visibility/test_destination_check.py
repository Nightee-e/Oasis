import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import destination_check as d


def rows(name):
    with (d.HERE/name).open(encoding="ascii",newline="") as f:
        return list(csv.DictReader(f))


class DestinationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _,cls.slots,cls.phase,_ = d.J["pattern"](90,3)
        cls.results = rows("destination-results.csv")

    def test_admission_before_service_is_insufficient(self):
        self.assertEqual(d.conflict(self.phase,self.slots),(56,38))
        wrong = list(self.slots)
        wrong[2095] = 1
        with self.assertRaises(ValueError):
            d.conflict(self.phase,wrong)

    def test_certificates_without_rust_or_delivery_log(self):
        records=rows("destination-cuts.csv")
        self.assertEqual(len(records),27)
        with TemporaryDirectory() as tmp:
            for label,folder,extra in d.prepare(Path(tmp)):
                bound=0
                for s in range(4):
                    cuts=[[int(r[k]) for k in d.CUTS[2:]] for r in records
                          if r["input"]==label and int(r["source"])==s]
                    data=(folder/f"lag-1-{s}.bin").read_bytes()
                    check=lambda v: d.verify_cuts(self.phase,self.slots,data,extra,v)
                    bound+=check(cuts)
                    with self.assertRaises(ValueError):
                        check(cuts+cuts[:1])
                    cuts[0][2]+=1
                    cuts[0][-1]+=1
                    with self.assertRaises(ValueError):
                        check(cuts)
                self.assertEqual(bound,1709 if label=="original" else 1829)

    def test_route_projection_and_inverse(self):
        for size in (4,8,16,32,100,500,1000,500000):
            self.assertEqual(500000%size,0)
            for g in range(1250):
                for s in (0,1,2,3,size-1):
                    dest=(s+g)%size
                    self.assertEqual(dest%4,(s+g)%4)
                    self.assertEqual((dest-g)%size,s)
        for d0 in (2,4,8,16,32,100,500,1000,1250):
            self.assertEqual(500000%d0,0)

    def test_counts_and_bounds(self):
        self.assertEqual(len(self.results),132)
        for label in ("original","defer","early"):
            for name in ("plus","minus"):
                group=[r for r in self.results if (r["input"],r["direction"])==(label,name)]
                values={(r["method"],int(r["parameter"])):int(r["miss"]) for r in group}
                self.assertEqual(len(values),22)
                lower=values["source",1]
                for r in group:
                    self.assertEqual(int(r["done"])+int(r["miss"]),450000)
                    self.assertEqual(r["rounds"],"2")
                    if r["method"]!="sink":
                        self.assertGreaterEqual(int(r["miss"]),lower)
                self.assertEqual(values["capped",13],lower)
                self.assertEqual(values["capped",12],lower+2*int(label!="original" and name=="minus"))
                self.assertEqual(values["quota",1250],
                                 {"original":78242,"defer":230111,"early":87954}[label])
        # With a unique destination per group, a missed appointment cannot be reused.
        with (d.WIN/"fast-pairs.csv").open(encoding="ascii",newline="") as f:
            fixed=sum(int(r["fixed"]) for r in csv.DictReader(f)
                      if r["lanes"]=="2" and r["service"]=="3" and r["hz"]=="90")
        # Win counts a packet that arrives part-way through a gate if its
        # individual subslot is still ahead. Here the eligibility cut is earlier.
        self.assertEqual(fixed,375521)
        with TemporaryDirectory() as tmp:
            opportunities=[t for t,n in enumerate(self.slots) for _ in range(n)]
            for label,folder,extra in d.prepare(Path(tmp)):
                eligible=0
                for source in range(4):
                    lag=(folder/f"lag-1-{source}.bin").read_bytes()
                    for i,tick in enumerate(opportunities):
                        eligible+=100*(i//1250)+self.phase[i%1250]+lag[i]+extra<=tick
                expected=next(r for r in self.results if r["input"]==label and
                              r["method"]=="quota" and r["parameter"]=="1250")
                self.assertEqual(eligible,int(expected["done"]))
                if label=="original":
                    self.assertEqual(fixed-eligible,3763)

    def test_bad_matching(self):
        from struct import pack
        with TemporaryDirectory() as tmp:
            target=Path(tmp)/"trace"
            for g in (3,1250,800):
                target.write_bytes(pack("<4H",0,g,65535,65535)+bytes(8*(d.N-1)))
                # At t=0, 0 and 3 collide at sink 0. 1250 is invalid. The
                # last trace arrives one tick after its first send.
                with self.assertRaises(ValueError):
                    d.read_trace(target,self.phase,self.slots,[bytes([1])*d.N if g==800 else bytes(d.N)]*4,0,1)


if __name__=="__main__":
    unittest.main()
