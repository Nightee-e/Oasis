"""Fast boundary, fault and inverse checks. The slower class audit is separate."""
import random
import unittest
from pathlib import Path
from runpy import run_path

rr = run_path(str(Path(__file__).with_name("regional_routes.py")))
Layout = rr["Layout"]
S = 10_000


class RegionalTests(unittest.TestCase):
    def test_range_and_root(self):
        for mode in ("dual", "alternate"):
            graph = Layout(mode)
            for bad in (-1, 10**10, 1.0, True):
                self.assertRaises(ValueError, graph.parent, bad, 0)
                self.assertRaises(ValueError, graph.children, bad, 1)
            self.assertRaises(ValueError, graph.path, 0, 2)
            self.assertRaises(ValueError, graph.inspect, 1, 1_000_000)
            for t in (0, 1):
                self.assertEqual(graph.path(0, t), (0,))
                self.assertEqual(len(graph.children(0, t)), 9)
                self.assertEqual(graph.depth(0, t), 0)
            shared = set(graph.children(0, 0)) & set(graph.children(0, 1))
            self.assertEqual(len(shared), 0 if mode == "dual" else 9)
        self.assertRaises(ValueError, Layout, "unknown")

    def test_shift_and_special_entry(self):
        g = Layout("alternate")
        self.assertEqual(g.path(999_999*S, 1),
                         tuple(r*S for r in (0, 1, 90, 990, 9990, 99990, 999999)))
        for j in range(10):
            r = j*S + 5 if j else 0
            for branch in range(1, 10):
                for t in (0, 1):
                    self.assertEqual(g.parent(r*S + branch, t),
                                     (branch*100_000 + (j+t) % 10)*S)
        d = Layout("dual")
        for j in range(1, 10):
            r = j*S + 5
            reserved = ((j+1) % 9 + 1) * 1000 + 111
            self.assertEqual(d.depth(r*S, 1), 10)
            self.assertEqual(d.depth(r*S + reserved, 1), 5)
            self.assertNotEqual(d.depth(r*S + reserved, 0), 5)

    def test_leaf_rebalance_boundaries(self):
        alt = Layout("alternate")
        for r in (100_000, 100_010, 999_999):
            base = (r//10) % 2
            for pos in (4999, 5000, 5454, 5455, 5999, 6000):
                a = alt.parent(r*S + pos, 0)//S
                b = alt.parent(r*S + pos, 1)//S
                self.assertEqual((a == r)+(b == r), 1)
                if pos // 1000 == 5:
                    self.assertEqual(a == r, bool(base) ^ (pos < 5455))

    def test_full_exchange_involutions(self):
        for r in (0, 1, 10000, 123456, 999999, *(p*S+5 for p in range(1, 10))):
            for pos in range(S):
                other = rr["_swap"](r, pos)
                self.assertEqual(rr["_swap"](r, other), pos)
                if pos < 1000 and (pos or r):
                    self.assertTrue(1000 <= other < S)
                    if pos:
                        self.assertEqual(str(pos)[0], str(other)[0])

    def test_sampled_inverse_and_withdrawals(self):
        rng = random.Random(20261230)
        nodes = [1, 1111, S-1, S, 10**9-1, 10**9, 2**32, 10**10-1]
        nodes.extend(rng.randrange(10**10) for _ in range(2048))
        for mode in ("dual", "alternate"):
            g = Layout(mode)
            for node in nodes:
                paths = [g.path(node, t) for t in (0, 1)]
                for t, chain in enumerate(paths):
                    for parent, child in zip(chain, chain[1:]):
                        self.assertIn(child, g.children(parent, t))
                a, b = [{v//S for v in path[1:-1]} for path in paths]
                self.assertTrue(a.isdisjoint(b))
        # The destination still watches when its region stops relaying.
        r = Layout("alternate").inspect(10**10-1, 999999)
        self.assertEqual([x["survives"] for x in r["paths"]], [True, False])
        # A non-source relay in region 0 must count. The source itself must not.
        x = Layout("alternate").inspect(10, 0)
        self.assertEqual(sum(y["survives"] for y in x["paths"]), 1)
        y = Layout("alternate").inspect(1, 0)
        self.assertTrue(all(p["survives"] for p in y["paths"]))


if __name__ == "__main__":
    unittest.main()
