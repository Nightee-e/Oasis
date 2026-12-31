import unittest
from itertools import product

import guard_bound as b


class GuardBound(unittest.TestCase):
    def test_original_clock_rounding_is_conservative(self):
        # Equality works. One internal unit late misses the hard limit.
        self.assertEqual(b.slack(10*b.NS,10*b.NS+b.WIDTH),0)
        self.assertEqual(b.slack(10*b.NS+1,10*b.NS+b.WIDTH),-1)
        self.assertEqual(b.slack(10*b.NS,10*b.NS+b.WIDTH-1),-1)

    def test_skipping_arbitrary_releases_never_exceeds_envelope(self):
        rows = [(1,5,False),(3,7,True),(6,10,True),(8,12,False),(10,14,False)]
        for delay in range(5):
            bound = b.upper(rows,2,delay)
            seen = 0
            for choices in product(range(-1,delay+1),repeat=len(rows)):
                last = required = -2
                for (lo,hi,opt),d in zip(rows,choices):
                    a = max(lo,last+2)
                    if not opt:
                        seen = max(seen,a-max(lo,required+2))
                    if d<0 or a+d>hi:
                        continue
                    last = a+d
                    if not opt:
                        required = last
            self.assertLessEqual(seen,bound)
        self.assertGreater(seen,0)

    def test_zero_dead_time_and_omitted_optional(self):
        self.assertEqual(b.upper([(0,5,False),(10,15,False)],5,4),0)
        self.assertEqual(b.upper([(0,5,True),(5,10,False)],5,0),0)
        self.assertEqual(b.upper([(0,5,True),(5,10,False)],5,2),2)


if __name__=="__main__":
    unittest.main()
