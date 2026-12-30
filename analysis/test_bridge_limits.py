import unittest
from itertools import product

import bridge_limits as b


class Limits(unittest.TestCase):
    def test_lower_bound_all_rotations(self):
        cases = list(product((0,1),repeat=4))
        for a,c in product(cases,repeat=2):
            if min(sum(a),sum(c))<2:
                continue
            lower = b.needs(a,c,2)
            for k,bound in enumerate(lower):
                u = a[k:]+a[:k]
                v = c[k:]+c[:k]
                required = max(0,2-min(sum((u+v)[i:i+4]) for i in range(5)))
                self.assertEqual(required,bound)
                for mid in cases:
                    seq = u+mid+v
                    if all(sum(seq[i:i+4])>=2 for i in range(9)):
                        self.assertGreaterEqual(sum(x>y for x,y in zip(mid,v)),bound)

    def test_inclusive_activation_and_wrap(self):
        self.assertEqual(b.span([True,False,True,False,False]),[0,1,0,2,1])
        self.assertEqual(b.span([False,True,False]),[1,0,2])

    def test_last_slot_and_empty_interval(self):
        self.assertEqual(b.opportunities([1]+[0]*63, [1,62], [0,2]), [0,1])
        self.assertEqual(b.opportunities([0]*63+[1], [0,0], [0,1]), [0,1])


if __name__=="__main__":
    unittest.main()
