from itertools import product
from collections import Counter
from pathlib import Path
from runpy import run_path
from random import Random
import unittest

import pair_cuts as p


class PairCuts(unittest.TestCase):
    def test_mac_histogram_cuts(self):
        mac = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/quota_order.py"))
        rng = Random(8241300306)
        for _ in range(400):
            h = rng.randrange(1,201)
            g = rng.randrange(h+1)
            a,b = [[rng.randrange(g+1) for _ in range(h)] for _ in range(2)]
            # The two sweeps break ties on the right cut in opposite directions.
            self.assertEqual(p.worst(a,b,g)[:2],mac["worst"](h,g,Counter(a),Counter(b))[:2])

    def test_loss_of_one_region_and_prior_commitments(self):
        mac = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/room_roles.py"))
        for name,lost in (("spread",0),("concentrated",3)):
            for source in (True,False):
                pools = mac["example"](name)
                # High tier uses only the high-rated IOG class. At the floor
                # one additional physical device per domain also qualifies.
                base = [(q,dict(counts,IOG=counts["IOG"]+1)) for q,counts in pools]
                self.assertEqual(mac["solve"](pools,"split",source)["worst_missing"],0)
                self.assertEqual(mac["solve"](pools,"split",source,1,2)["worst_missing"],lost)
                self.assertEqual(mac["solve"](base,"split",source,1,2)["worst_missing"],0)
        for h in range(2,10):
            for q in range(1,h+1):
                # Choose the first q offsets, suppress both directions
                # incident to the withdrawn endpoint and only those.
                pairs = {(s,(s+g)%h) for s in range(h) for g in range(q)}
                cases = [set(e for e in pairs if e[side]!=r)
                         for side in range(2) for r in range(h)]
                self.assertTrue(all(len(case)==(h-1)*q for case in cases))
                self.assertFalse(set.intersection(*cases))

    def test_every_cyclic_mask_and_prefix(self):
        for h in range(1,10):
            for bits in product((0,1),repeat=h):
                x = sum(bits)
                for g in range(h+1):
                    degrees = sorted(sum(bits[(j-i)%h] for i in range(g)) for j in range(h))
                    for m in range(h+1):
                        bound = p.crossing(h,g,x,m)
                        self.assertLessEqual(bound,sum(degrees[:m]))
                        if bits==tuple(sorted(bits)):
                            self.assertEqual(bound,sum(degrees[:m]))

    def test_empty_single_group_and_full_ring(self):
        self.assertEqual(p.worst([],[],0)[0],0)
        self.assertEqual(p.worst([0],[1],1)[0],0)
        self.assertEqual(p.worst([1],[1],1)[0],1)
        self.assertEqual(p.worst([0,1],[1,0],1)[0],0)
        self.assertEqual(p.worst([1,1,1],[2,2,2],3)[0],3)
        for left,right,g in (([1],[],1),([0],[0],2),([-1],[1],1),([2],[1],1)):
            with self.assertRaises(ValueError):
                p.worst(left,right,g)

    def test_sweep_matches_all_cut_sizes(self):
        for h in range(1,8):
            for g in range(1,h+1):
                left = sorted((3*i+1)%(g+1) for i in range(h))
                right = sorted((5*i+2)%(g+1) for i in range(h))
                expected = min(sum(left[:h-x])+sum(right[:h-m])+p.crossing(h,g,x,m)
                               for x in range(h+1) for m in range(h+1))
                self.assertEqual(p.worst(left,right,g)[0],expected)
                self.assertEqual(p.worst(right,left,g)[0],expected)


if __name__=="__main__":
    unittest.main()
