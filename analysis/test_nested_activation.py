from itertools import combinations
import unittest

import nested_activation as n


class Activation(unittest.TestCase):
    def test_partial_enrollment_exhaustively(self):
        extra = [0,0,1,2,5]
        for size in range(len(extra)+1):
            actual = [sum(chosen) for chosen in combinations(extra,size)]
            self.assertEqual(n.bounds(extra,size),(min(actual),max(actual)))

    def test_both_modes_need_the_same_center(self):
        # Per-gate maximum radii differ. Gate 2 would be best but is not strict.
        self.assertEqual(n.common([([0,0,1,0,0],[1,2,3,2,1]),
                                   ([0,0,0,0,0],[0,1,3,2,0])]),(3,2))

    def test_no_shared_activation(self):
        with self.assertRaises(ValueError):
            n.common([([1,0],[0,0]),([0,1],[0,0])])

    def test_version_uses_nominal_not_service_time(self):
        # A pre-pivot action sent in the following second still needs the old grant.
        old = {(8999,0):(9001,0),(0,0):(1,1),(1,1):(2,0)}
        self.assertEqual(n.version_counts(old,0,2),(1,1))

    def test_mandatory_jobs_cannot_be_reclassified(self):
        old = {(0,0):(53,0)}
        with self.assertRaises(ValueError):
            n.profile(old,{(0,0):(54,0)},1)
        with self.assertRaises(ValueError):
            n.profile(old,{(100,0):(153,0)},1)
        self.assertEqual(n.profile(old,{(0,0):(52,0),(100,0):(154,0)},1),([1],[1]))


if __name__=="__main__":
    unittest.main()
