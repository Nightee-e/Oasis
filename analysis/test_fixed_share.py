from collections import Counter
import csv
from pathlib import Path
import subprocess
import tempfile
import unittest

import dual_check as d
import fixed_share as f


class FixedShare(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"slots.exe"
            subprocess.run(["rustc","--edition=2021",str(Path(__file__).with_name("dual_slots.rs")),
                            "-o",str(exe)],check=True)
            def table(mode):
                output = subprocess.check_output([str(exe),mode]).decode("ascii")
                return list(csv.DictReader(output.splitlines()))
            cls.original = table("--split-feedback")
            cls.aligned = table("--fixed-base")

    def test_unaligned_blocks(self):
        with self.assertRaisesRegex(ValueError,"different base"):
            f.allocate(self.original)

    def test_all_or_no_bonus(self):
        base,full = f.allocate(self.aligned)
        m,slack = d.verify(self.aligned)
        self.assertEqual(slack,3584)
        self.assertEqual(d.switches(m),72216)
        protected,_ = d.verify(base,34)
        fair,_ = d.verify(full,45)
        self.assertEqual(len(self.aligned)-len(full),20)
        self.assertEqual(len(full)-len(base),13750)
        self.assertEqual(f.gaps(full),({2:6,3:106,4:1138},57885280))
        self.assertEqual(f.gaps(base),({4:830,5:30,6:390},76756480))
        for i in range(1250):
            self.assertEqual(protected[i] & fair[i],protected[i])
            self.assertEqual(protected[i] & m[i],protected[i])
        self.assertEqual([r for r in full if r["layer"]!="bonus"],base)
        self.assertEqual([r for r in self.aligned if r["kind"]!="pose"],
                         [{k:v for k,v in r.items() if k!="layer"} for r in base if r["layer"]=="public"])

    def test_partial_delivery_and_stale_fallback(self):
        base,full = f.allocate(self.aligned)
        # Every group independently suppresses a different subset each second.
        got = [[] for _ in range(1250)]
        for second in range(3):
            for r in full:
                if r["kind"]!="pose":
                    continue
                g,c = int(r["id"]),int(r["cycle"])
                if r["layer"]=="base" or (g+c+second)%3==0:
                    got[g].append((90*second+c,second*10**9+int(r["start_ns"])))
        for seq in got:
            mask = sum(1<<c for c,_ in seq)
            counts = [((mask>>k)&((1<<90)-1)).bit_count() for k in range(181)]
            self.assertTrue(34<=min(counts)<=max(counts)<=45)
            self.assertLessEqual(max(b-a for (_,a),(_,b) in zip(seq,seq[1:])),76756480)
        # Reusing a missing grant for the previous owner can double book the port.
        old = {r["start_ns"]:r for r in self.aligned}
        k = next(i for i,r in enumerate(full) if r["layer"]=="bonus" and
                 r["id"]!=old[r["start_ns"]]["id"])
        with self.assertRaisesRegex(ValueError,"overlap"):
            d.verify(full[:k+1]+[old[full[k]["start_ns"]]]+full[k+1:],45)
        with self.assertRaisesRegex(ValueError,"delivery count"):
            d.verify(full[:k]+full[k+1:],45)

    def test_four_misses_are_necessary_with_these_free_samples_and_busy_counts(self):
        _,full = f.allocate(self.aligned)
        free = {g:[] for g in range(3,1250,4)}
        busy = Counter()
        for r in full:
            if r["kind"]!="pose" or int(r["id"]) not in free:
                continue
            j = int(r["period"])
            if int(r["start_ns"]) >= (j*25+20)*10**6:
                free[int(r["id"])].append(int(r["cycle"]))
            else:
                busy[int(r["cycle"])] += 1
        gaps = Counter((a,z) for s in free.values() for a,z in zip(s,s[1:]+[90+s[0]])
                       if 86<=a and z<=93 and z-a>4)
        self.assertEqual(gaps,{(86,93):85,(86,91):75,(88,93):51})
        self.assertEqual(sum(busy[c%90] for c in range(87,93)),165)
        self.assertGreater(sum(gaps.values()),165)

    def test_loss_boundaries(self):
        _,full = f.allocate(self.aligned)
        self.assertEqual(f.loss_limits(full,1),(4560064,99904640))
        self.assertEqual(f.loss_limits(full,11),(174804512,324518432))
        # One nanosecond inside each end hits all twelve packets of this run.
        seq = [int(r["start_ns"]) for r in full if r["kind"]=="pose" and r["id"]=="441"]
        start,end = seq[4]+4767,seq[15]+1
        self.assertEqual(end-start,174804514)
        self.assertEqual(sum(t>=end or t+4768<=start for t in seq),33)

    def test_one_person_per_fixed_reservation(self):
        _,full = f.allocate(self.aligned)
        # Continue around 2500 matchings per phase without resetting each second.
        phases = [[] for _ in range(4)]
        for r in full:
            if r["kind"]=="pose":
                phases[int(r["id"])%4].append((int(r["cycle"]),int(r["start_ns"])))
        self.assertEqual([len(s) for s in phases],[14085,14085,14040,14040])
        self.assertGreater(91112960+596*10000*6,125000000)
        for degree,minimum,misses,gap in ((10000,5,17,199761600),(5000,11,10,122992672),
                                          (2500,22,6,75869632),(1250,45,4,52915104)):
            worst = longest = 0
            for p,seq in enumerate(phases):
                n = len(range(p,degree,4))
                self.assertGreaterEqual(n,max(Counter(c for c,_ in seq).values()))
                self.assertEqual(len(seq)//n,minimum)
                after = seq[n:]+[(c+90,t+10**9) for c,t in seq[:n]]
                worst = max(worst,max(b-a-1 for (a,_),(b,_) in zip(seq,after)))
                longest = max(longest,max(b-a for (_,a),(_,b) in zip(seq,after)))
            self.assertEqual((worst,longest),(misses,gap))


if __name__=="__main__":
    unittest.main()
