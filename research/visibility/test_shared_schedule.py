from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import unittest

import shared_schedule as s


def read(name):
    with (s.HERE/name).open(newline="",encoding="ascii") as f:
        return list(csv.DictReader(f))


class SharedTables(unittest.TestCase):
    def test_packing(self):
        values = [(k*101)%1250 if k%9 else s.EMPTY for k in range(s.N)]
        values[-1] = s.EMPTY
        raw = s.pack(values)
        self.assertEqual(len(raw),154688)
        self.assertEqual([s.at(raw,k) for k in range(s.N)],values)
        for index in (-1,s.N):
            with self.assertRaises(ValueError):
                s.at(raw,index)
        values[0] = s.K
        with self.assertRaises(ValueError):
            s.pack(values)

    def test_all_on_time(self):
        _,slots,phase,_ = s.p["J"]["pattern"](90,3)
        zero = bytes(s.N)
        plan,passes = s.build(phase,slots,zero)
        self.assertEqual((plan.count(s.EMPTY),passes),(0,2))
        ages = s.verify(s.pack(plan),phase,slots,zero)
        self.assertEqual(s.audit(ages)[:6],[s.N,0,90,0,0,0])
        with self.assertRaises(ValueError):
            s.verify(s.pack(plan)[:-1],phase,slots,zero)
        plan[1] = plan[0]
        with self.assertRaises(ValueError):
            s.verify(s.pack(plan),phase,slots,zero)

    def test_bounds_and_witnesses(self):
        results=read("shared-schedule.csv")
        self.assertEqual(len(results),6)
        records=read("shared-cuts.csv")
        _,slots,phase,_=s.p["J"]["pattern"](90,3)
        with TemporaryDirectory() as tmp:
            for label,folder,_ in s.p["prepare"](Path(tmp)):
                if label=="defer":
                    continue
                lags=[(folder/f"lag-1-{j}.bin").read_bytes() for j in range(4)]
                prev=bytes(s.N)
                missed=0
                for rule,bound in s.bounds(lags):
                    self.assertTrue(all(a<=b for a,b in zip(prev,bound)))
                    self.assertTrue(all(all(x<=y for x,y in zip(v,bound)) for v in lags))
                    prev=bound
                    key=(label,rule)
                    row,=[r for r in results if (r["input"],r["bound"])==key]
                    windows=[[int(r[k]) for k in s.CUTS[2:]] for r in records
                             if (r["input"],r["bound"])==key]
                    loss=s.p["verify_cuts"](phase,slots,bound,0,windows)
                    self.assertEqual(loss,int(row["miss"]))
                    self.assertEqual(loss+int(row["assigned"]),s.N)
                    self.assertLessEqual(missed,loss)
                    missed=loss

    def test_frozen_schedule(self):
        cases=read("destination-static.csv")
        self.assertEqual(len(cases),24)
        for r in cases:
            n,ok,miss=[int(r[k]) for k in ("planned","done","miss")]
            self.assertEqual(ok+miss,450000)
            self.assertLessEqual(ok,n)
            if r["source"]==r["target"] and r["rotation"]=="0":
                self.assertEqual(n,ok)


if __name__=="__main__":
    unittest.main()
