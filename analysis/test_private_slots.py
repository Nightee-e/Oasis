"""Check local destination quotas and simultaneous subslots against all small private inputs."""
from itertools import product
from pathlib import Path
from runpy import run_path
import unittest

colour = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/port_colours.py"))["colour_friends"]


def quotas(states):
    return [tuple(map(max,zip(*source))) for source in states]


class PrivateInputs(unittest.TestCase):
    def test_full_square(self):
        for k in range(4):
            rows = [(x,y) for x in range(k+1) for y in range(k+1-x)]
            for a,b,c,d in product(rows,repeat=4):
                states = ((a,b),(c,d))
                safe = all(x[j]+y[j]<=k for x,y in product(*states) for j in range(2))
                q = quotas(states)
                self.assertEqual(safe,all(sum(col)<=k for col in zip(*q)))
                if not safe or not all(max(map(sum,s))==k for s in states):
                    continue
                self.assertEqual([sum(r) for r in q],[k,k])
                edges = [(i,2+j) for i,row in enumerate(q) for j,n in enumerate(row) for _ in range(n)]
                plan = list(zip(edges,colour(edges,k),strict=True))
                for t in range(k):
                    pairs = [edge for edge,slot in plan if slot==t]
                    self.assertEqual(sorted(i for i,_ in pairs),[0,1])
                    self.assertEqual(sorted(j for _,j in pairs),[2,3])

    def test_idle_peer_does_not_create_a_fixed_send_slot(self):
        # Source 0 can choose either receiver when source 1 never sends.
        q = quotas((((1,0),(0,1)),((0,0),)))
        self.assertEqual(q,[(1,1),(0,0)])
        with self.assertRaises(ValueError):
            colour([(0,2),(0,3)],1)


if __name__ == "__main__":
    unittest.main()
