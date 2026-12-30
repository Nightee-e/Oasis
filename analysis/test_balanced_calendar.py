import unittest

import balanced_calendar as b


class FairSlots(unittest.TestCase):
    def test_deleting_between_two_misses_across_wrap_is_forbidden(self):
        present = bytearray([1])*b.N
        present[-b.K] = 0
        self.assertEqual(b.adjacent(present,0),1)
        present[b.K] = 0
        self.assertGreaterEqual(b.adjacent(present,0),2)
        present[b.K] = 1
        present[-2*b.K] = 0
        self.assertGreaterEqual(b.adjacent(present,0),2)

    def test_a_subslot_is_shared_and_a_group_cannot_count_twice(self):
        # Two groups can use only the same subslot in generation 0. Later,
        # one has no opportunity while its peer could use either of two.
        windows = [range(0)]*b.N
        windows[0] = windows[1] = range(7,8)
        windows[b.K] = range(13,15)
        self.assertEqual(b.bound(windows,[0,1]),2)
        self.assertEqual(b.bound(windows,[0]),2)

    def test_last_generation_can_use_a_slot_after_the_seam(self):
        slots = bytearray(b.T)
        slots[0] = 2
        slots[1] = 1
        phase = [99]*b.K
        delays = bytearray([1])*b.N
        windows = b.intervals(phase,slots,delays)
        self.assertEqual(list(windows[-1]),[3,4,5])
        self.assertEqual(list(windows[0]),[])


if __name__ == "__main__":
    unittest.main()
