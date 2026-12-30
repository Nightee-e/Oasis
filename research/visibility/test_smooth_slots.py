"""Cross-check public T work, whole blocks and both clocks independently of the EDF loop."""
import csv
from itertools import accumulate
from math import ceil
from pathlib import Path
import unittest

import frame_replay as f
import smooth_slots as s
import elastic_slots as e

ROOT = Path(__file__).resolve().parent


class SmoothTest(unittest.TestCase):
    def test_caps_and_invalid(self):
        for hz,groups,limit in [(60,4425,766),(90,6637,511)]:
            for offset in (0,s.shift_for(hz,None)):
                self.assertEqual(s.cut(hz,offset),(3965760,15360,groups,limit))
                self.assertGreater((limit+1)*groups+3981120,59*125000)
                with self.assertRaises(ValueError):
                    s.schedule(hz,limit+1,offset)
                for price in (440,limit):
                    appointments = list(s.reservations(hz,price,offset))
                    self.assertEqual(len(appointments),1250*hz)
                    scale = hz//10
                    for j,(start,at) in enumerate(appointments):
                        self.assertGreaterEqual(at,(start+1_000_000)*scale)
                        self.assertLessEqual(at+price*8*scale,(start+8_000_000)*scale)
                        if j:
                            self.assertGreaterEqual(at-appointments[j-1][1],price*8*scale)
            for offset in (-1,7*hz//10):
                with self.assertRaises(ValueError):
                    s.schedule(hz,440,offset)
        with self.assertRaises(ValueError):
            s.replay([1,1],[True,False],[(0,1,1)])

    def test_fixed_work_integer_bounds(self):
        for hz,mandatory,price in [(60,3912,867),(90,5862,578)]:
            a = hz//10
            high,tails,_ = s.streams(hz)
            # Witness is the agreed table. This is not an arbitrary port lower bound.
            groups = [s.phase(i) for i in range(1250)]
            need = sum(482*a<=100*y+p and 100*y+p+7*a<=541*a
                       for y in range(hz) for p in groups)
            self.assertEqual(need,mandatory)
            self.assertEqual((125000*59-3981120)//need,price)
            self.assertEqual(sum(high)+sum(n*320 for _,_,n in tails[0]),57638720)
        self.assertEqual(ceil((3981120+3912*811)/354),20209)
        self.assertEqual(ceil((57638720+112500*811)/9000),16542)
        with self.assertRaises(ValueError):
            e.plan(90,16541,811)

    def test_certificates(self):
        with (ROOT/"elastic-bounds.csv").open() as src:
            saved = list(csv.reader(src))[1:]
        calculated = list(e.results())
        self.assertEqual([[int(x) for x in row] for row in saved],calculated)
        for row in calculated:
            hz,budget,size,_,width = row[:5]
            parity,i,w,fixed,required = row[-5:]
            self.assertGreater(fixed+size*required,budget*w)
            self.assertEqual(required,e.samples(i+w-width+2)-e.samples(i))
            plan = e.plan(hz,budget,size)
            first,nums,carry,_,_ = plan
            self.assertEqual(first,0)
            entries = e.times(hz,budget,size,plan)
            self.assertEqual(len(entries),1250*hz)
            self.assertTrue(all(l[2]<=r[1] for l,r in zip(entries,entries[1:])))
            self.assertLessEqual(entries[-1][2],entries[0][1]+entries[0][3]*10**9)
            high,tails,_ = s.streams(hz)
            # Build the residual byte stream again, with a fresh block alignment at a drain.
            drain = 2892 if (hz,budget)==(60,20209) else None
            cuts = [0]+([drain] if drain else [])+[len(nums)]
            begins,ends = [0],[0]
            for start,stop in zip(cuts,cuts[1:]):
                prefix = list(accumulate((budget-high[k]-nums[k]*size
                                          for k in range(start,stop)),initial=0))
                base = ends[-1]
                full = prefix[-1]//320
                for j,n in enumerate(prefix[1:]):
                    self.assertEqual(carry[start+j],(-prefix[j])%320)
                    begins.append(base+min(full,(n+319)//320))
                    ends.append(base+n//320)
                self.assertEqual(begins[-1],ends[-1])
            h = list(accumulate(high*2,initial=0))
            for par,t,length,work in e.pressure((high,tails)):
                r,j=divmod(t+length,len(nums))
                available = 320*(r*ends[-1]+ends[j]-begins[t])
                self.assertGreaterEqual(available+h[t+length]-h[t],work)

    def test_frame_counts(self):
        data = f.rows(ROOT/"frame-udp-mac.csv")
        f.audit(data)
        self.assertEqual(sum(r["received"] for r in data),1_500_000)
        self.assertEqual(sum(r["ready_1ms"] for r in data),1_500_000)
        self.assertEqual(sum(r["early_440"] for r in data if r["width"]==50),750_000)
        for row in data:
            if row["flex_B"]!=-1:
                self.assertEqual(row["flex_hit"],row["packets"])
        data[0]["by_plan"] -= 1
        with self.assertRaises(ValueError):
            f.audit(data)


if __name__=="__main__":
    unittest.main()
