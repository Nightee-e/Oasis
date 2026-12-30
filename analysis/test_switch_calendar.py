import unittest

import switch_calendar as s


class Switch(unittest.TestCase):
    def test_between_service_times(self):
        # One old reservation executes at tick 1, one new at tick 3.
        a = {(0,7):(1,0)}
        b = {(0,7):(3,0)}
        dup,miss,bad,strict = s.seams(a,b,5)
        self.assertEqual(dup,[0,0,1,1,0])
        self.assertEqual(miss,[0]*5)
        self.assertEqual(bad,dup)
        self.assertEqual(strict,[0,1,1,1,0])
        self.assertEqual(s.seams(b,a,5)[1],dup)

    def test_past_the_seam_and_same_tick_replace(self):
        a = {(4,3):(5,0),(1,6):(2,0)}
        b = {(4,4):(5,0),(1,6):(2,1)}
        dup,miss,bad,strict = s.seams(a,b,5)
        self.assertEqual(dup,miss)
        self.assertEqual(bad,[2,0,0,0,0])
        self.assertEqual(strict,[2,0,1,0,0])

    def test_identical_span_is_half_open(self):
        r = s.radius([1,0,0,0,0,1])
        self.assertEqual(r,[0,0,1,2,1,0])
        self.assertEqual(s.radius([0,0,1,1,0,0]),[2,1,0,0,0,1])


if __name__=="__main__":
    unittest.main()
