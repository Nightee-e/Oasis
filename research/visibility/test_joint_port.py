import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import joint_input as j
import joint_report as r


class JointTest(unittest.TestCase):
    def test_boundary(self):
        for nominal in range(101):
            self.assertEqual(j.lag(nominal,0),64)
            for delay in (0,1,61,62,63):
                exact = 10**6+(nominal+delay)*10**6//9
                self.assertEqual(j.lag(nominal,exact),delay)
                self.assertEqual(j.lag(nominal,exact+1),min(delay+1,63))
        with self.assertRaises(ValueError):
            j.lag(3,100)

    def test_same_measurements(self):
        cases = j.gates(j.HERE/"joint-lags.csv")
        self.assertEqual(len(cases),8)
        with (j.HERE/"fields-udp-mac.csv").open(newline="") as f:
            old = [row for row in csv.DictReader(f) if row["adaptive"]=="2"]
        self.assertEqual(len(old),8)
        for row in old:
            lags = cases[int(row["fast"]),int(row["trial"])]
            self.assertEqual(lags.count(0),int(row["ready_1ms"]))
            self.assertEqual(max(lags),j.lag(0,int(row["max_ns"])))
        self.assertEqual(len(set(map(bytes,cases.values()))),5)

    def test_ranges(self):
        with TemporaryDirectory() as d:
            f = Path(d)/"test.csv"
            for rows in ("0,0,1,112499,0","0,0,0,100,1","0,0,0,112500,65",
                         "0,0,0,2,0\n0,0,1,112499,1","0,0,0,0,1"):
                f.write_text("fast,trial,first,count,lag\n"+rows+"\n")
                with self.assertRaises(ValueError):
                    j.gates(f)

    def test_totals(self):
        with (j.HERE/"joint-summary.csv").open(newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames,r.OUTPUT)
            rows = list(reader)
        self.assertEqual(len(rows),64)
        by = {(int(x["fast"]),int(x["trial"]),int(x["plan"]),x["kind"]):x for x in rows}
        self.assertEqual(len(by),64)
        for (fast,trial,plan,kind),x in by.items():
            self.assertEqual(int(x["done"])+int(x["queue_drop"]),int(x["batches"]))
            self.assertEqual(int(x["lost"])+int(x["late"])+int(x["empty"]),0)
            self.assertEqual(int(x["cases"]),len(r.KINDS[kind]))
            if fast:
                self.assertEqual(list(x.values())[2:],list(by[1,0,plan,kind].values())[2:])
            if kind=="shift":
                self.assertEqual([int(x[k]) for k in ("queue_drop","fluid_short","failed")],
                                 [76,9169,33] if plan==2 else [0,0,0])
            if kind=="mixed":
                self.assertEqual(int(x["queue_drop"]),869 if plan==2 else 566)
            if kind=="sync":
                self.assertEqual((int(x["streak"]),int(x["max_gap"])),(5,634))


if __name__=="__main__":
    unittest.main()
