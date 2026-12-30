from collections import Counter
import csv
from math import gcd
import unittest

import window_floor as w
import wire_pressure as z


def records(name):
    with (w.HERE/name).open(encoding="ascii",newline="") as f:
        return list(csv.DictReader(f))


class WindowTest(unittest.TestCase):
    def test_optimum(self):
        self.assertEqual(w.upper(),(3981120,5693,5048,645))
        baseline,chosen = w.old(),w.stored()
        self.assertEqual(chosen[:5],baseline[:5])
        self.assertEqual(chosen,w.build(645))
        w.a["verify"](*chosen)
        self.assertEqual(sum(chosen[5][4338:4869]),5693)
        self.assertEqual(sum(chosen[5][4401:4869]),5048)
        values = w.windows(chosen)
        self.assertEqual(min(values),645)
        for t in (476,9476,14157):
            self.assertEqual(values[t%9000],645)
        self.assertEqual(min(w.windows(baseline)),0)
        with self.assertRaises(ValueError):
            w.build(646)

    def test_controls(self):
        cases = records("window-controls.csv")
        expected = {(2,"sync"):(2402936,3321),(3,"sync"):(2399178,3161),
                    (2,"mixed"):(158711,597),(3,"mixed"):(158711,554)}
        for (plan,method),totals in expected.items():
            rows = [r for r in cases if (int(r["plan"]),r["method"])==(plan,method)]
            self.assertEqual(len(rows),8 if method=="sync" else 2)
            self.assertEqual(tuple(sum(int(r[key]) for r in rows)
                                   for key in ("fluid_miss_B","fifo_miss_jobs")),totals)

    def test_fee_conservation(self):
        new = records("window-fees.csv")
        old = records("wire-shift.csv")
        self.assertEqual([(int(r["stride"]),int(r["side"])) for r in new],
                         [(s,d) for s in range(144) if gcd(s,144)==1 for d in (0,1)])
        self.assertEqual(len(old),len(new))
        for x,y in zip(new,old):
            for k in ("stride","side","price","jobs","inner_B","before_B","after_B","over_B","over_jobs"):
                self.assertEqual(x[k],y[k])
            self.assertEqual(sum(int(x[k]) for k in ("fluid_miss_B","fifo_miss_B","fifo_miss_jobs")),0)
        data = z.traces(z.ROOT,"ninety",90,1000000,True)
        for row in new:
            if row["stride"]=="67":
                side = int(row["side"])
                result = z.scenario([r[side] for r in data],90,3,"shift",-1,67)
                self.assertEqual(list(result),[int(row[k]) for k in z.FIELDS[6:]])

    def test_same_inputs(self):
        data=records("window-mac.csv")
        self.assertEqual(len(data),24)
        totals = Counter()
        for old,new in zip(data[::2],data[1::2]):
            for k in ("source","fast","trial","received","ready_1ms","max_ns"):
                self.assertEqual(old[k],new[k])
            self.assertEqual((old["plan"],new["plan"]),("2","3"))
            for r in (old,new):
                totals[int(r["fast"]),int(r["plan"])] += int(r["fixed"])
                self.assertTrue(int(r["ready_1ms"])<=int(r["fixed"])<=int(r["received"]))
        self.assertEqual(totals,{(-1,2):448068,(-1,3):448920,(0,2):447868,
                                 (0,3):448821,(1,2):450000,(1,3):450000})


if __name__=="__main__":
    unittest.main()
