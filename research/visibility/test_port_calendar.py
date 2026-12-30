import unittest
from random import Random

import port_colours as c
import verify_ports as v


class TestCalendar(unittest.TestCase):
    def test_every_period_and_upper_witness(self):
        limits = [(3732,3748),(3230,3244),(3057,3074),(2641,2658),
                  (2334,2343),(1925,1934),(792,805),(402,414)]
        for row, (lo,hi) in zip(v.read(),limits):
            roll, ns, cycles = v.verify(row)
            self.assertEqual((row["k"],roll,ns), (lo,lo+1,(8-row["delay"])*1000000))
            self.assertTrue(all(r <= 2 for r,_ in cycles))
            self.assertEqual(v.upper(row)[0],hi)

    def test_rejection(self):
        row = v.read()[0]
        with self.assertRaisesRegex(ValueError, "rolling"):
            v.verify(dict(row,k=row["k"]+1))
        with self.assertRaisesRegex(ValueError, "head overflow"):
            v.verify(dict(row,slots=[781]*1000))
        head, tails = v.model["parts"]("T",6,0)
        with self.assertRaisesRegex(ValueError, "tail overdue"):
            v.replay([0]*1000,[v.CAP]*1000,tails[0])

    def test_prefix_bound(self):
        # A counterexample to using only K slots per whole window.
        self.assertEqual(v.worst_gap([1,0,0,0,0,0,0,0],1), 8*v.CAP+160)
        self.assertEqual(v.worst_gap([2,0,0,0,0,0,0,0],1), 8*v.CAP)

    def test_multigraph(self):
        rng = Random(407)
        # Parallel arcs, both directions, and forced recolouring.
        for n in range(2,15):
            for k in (1,2,5,11,17):
                edges = []
                for _ in range(k):
                    order = list(range(n))
                    rng.shuffle(order)
                    edges.extend(zip(order, order[1:]+order[:1]))
                rng.shuffle(edges)
                colours = c.colour_friends(edges,k)
                self.assertEqual(set(colours), set(range(k)))
                for side in (0,1):
                    self.assertEqual(len({(e[side],z) for e,z in zip(edges,colours)}),n*k)
        with self.assertRaisesRegex(ValueError,"degree"):
            c.colour_friends([(0,1),(2,1)],1)
        with self.assertRaisesRegex(ValueError,"local"):
            c.colour_friends([(3,3)],5)

    def test_source_and_receiver(self):
        for lane in (0,1):
            for r in (0,1,2,5,12,10005,100000,100010,999999):
                used_out, used_in = set(), set()
                for p in range(10):
                    node = c.layout._node(r,p,lane)
                    pair = c.tree_colour(node,lane)
                    if pair:
                        self.assertNotIn(pair[1],used_in)
                        used_in.add(pair[1])
                    if p == 0:
                        for child in c.layout.children(node,lane):
                            pair = c.tree_colour(child,lane)
                            if pair:
                                self.assertNotIn(pair[1],used_out)
                                used_out.add(pair[1])
                self.assertTrue((used_out|used_in) <= set(range(10)))


if __name__ == "__main__":
    unittest.main()
