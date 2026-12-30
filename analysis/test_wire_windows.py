"""Certify the tight windows without running the FIFO or divisible-work schedulers."""
import csv
import json
from math import gcd
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
MAC = HERE.parent/"research"/"visibility"


class NarrowWindows(unittest.TestCase):
    def test_disjoint_windows_certify_all_shift_deficits(self):
        with (MAC/"low-slots.csv").open(encoding="ascii") as f:
            plan, = [r for r in csv.DictReader(f) if r["hz"]=="90"]
        self.assertEqual((plan["size"],plan["first"],plan["k"]),("596","0","1250"))
        phases = [t for t,n in enumerate(bytes.fromhex(plan["samples_hex"])) for _ in range(n)]
        slots = bytes.fromhex(plan["slots_hex"])*2
        traces = [r["wire"]["bins"] for r in map(json.loads,(HERE/"stream-ninety.jsonl").read_text().splitlines())
                  if r["case"]==1 and r["stream"]]
        windows = [(476,1061,2),(9476,1061,2),(14157,873,8)]
        for i,g,n in windows:
            self.assertEqual([k for k,t in enumerate(phases) if t==i%100],list(range(g,g+n)))
            self.assertEqual(list(slots[i:i+63]),[n]+[0]*62)
        self.assertEqual(len({i+j for i,_,_ in windows for j in range(63)}),3*63)
        with (MAC/"wire-shift.csv").open(encoding="ascii") as f:
            results = list(csv.DictReader(f))
        self.assertEqual([(int(r["stride"]),int(r["side"])) for r in results],
                         [(s,d) for s in range(144) if gcd(s,144)==1 for d in (0,1)])
        for row in results:
            stride,side = int(row["stride"]),int(row["side"])
            missing = 0
            for i,g,n in windows:
                need = sum(traces[k%4][side][1+(i//100+stride*(k//4))%144]
                           for k in range(g,g+n))
                if (stride,i)==(67,476):
                    self.assertEqual(need,(1454,1587)[side])
                missing += max(0,need-596*n)
            self.assertEqual(missing,int(row["fluid_miss_B"]))


if __name__=="__main__":
    unittest.main()
