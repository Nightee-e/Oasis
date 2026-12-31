from itertools import product
from pathlib import Path
import unittest

import stage_bounds as s


class StageBounds(unittest.TestCase):
    def test_observed_transitions_fit_each_matched_bound(self):
        for host,kind in product(("windows","mac"),("full","access")):
            path = Path(__file__).with_name(f"combined-{kind}-{host}.csv")
            for pair in s.p.audit(s.p.read(path)).values():
                for stage,(_,_,gl,gh,dl,dh,lo,hi) in s.compare(pair):
                    if stage=="all":
                        continue
                    indices = [s.p.STAGES.index(k) for k in s.STAGES[stage]]
                    g = sum(pair[1][f"x_{i}_7"] for i in indices)
                    d = sum(pair[1][f"x_7_{i}"] for i in indices)
                    self.assertTrue(gl<=g<=gh and dl<=d<=dh and lo<=g-d<=hi)

    def test_identical_ids_exhaustive(self):
        # 0 timely, 1 missed at this stage, 2 missed at another stage.
        observed = {}
        for combined in product(range(3), repeat=8):
            a, b = combined[:4], combined[4:]
            gain = sum(x != 0 and y == 0 for x, y in zip(a, b))
            drop = sum(x == 0 and y != 0 for x, y in zip(a, b))
            key = (4 - a.count(0), a.count(1), gain, 4 - b.count(0), b.count(1), drop)
            diff = sum((x == 1 and y == 0) - (x == 0 and y == 1) for x, y in zip(a, b))
            observed.setdefault(key, set()).add(diff)
        for key, actual in observed.items():
            gl, gh = s.limits(*key[:3])
            dl, dh = s.limits(*key[3:])
            self.assertEqual(actual, set(range(gl - dh, gh - dl + 1)))

    def test_mac_named_columns(self):
        path = Path(__file__).with_name("ingress-full-mac.csv")
        info = {k: v for _, k, *v in s.summary(path)}
        self.assertEqual(info["missed_gate"][:2], [1720, 248])
        self.assertEqual(info["skipped"][:2], [76, 46])
        self.assertEqual(info["late"][:2], [487, 528])
        self.assertEqual(info["all"][-2:], [1461, 1461])

    def test_generated_table(self):
        directory = Path(__file__).parent
        rows = []
        for access in ("full", "access"):
            for host in ("windows", "mac"):
                rows.extend(s.summary(directory / f"ingress-{access}-{host}.csv"))
        lines = [",".join(s.HEADER)] + [",".join(map(str, row)) for row in rows]
        self.assertEqual(lines, (directory / "stages-ingress.csv").read_text().splitlines())

    def test_impossible_intersection(self):
        for args in ((1, 2, 0), (2, 1, 3), (2, -1, 0), (2, 0, -1)):
            with self.assertRaises(ValueError):
                s.limits(*args)


if __name__ == "__main__":
    unittest.main()
