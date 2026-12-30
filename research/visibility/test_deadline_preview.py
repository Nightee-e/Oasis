"""Independent finite-state lower bound and checks of causal release decisions."""
import itertools
from pathlib import Path
import runpy
import unittest

root = Path(__file__).resolve().parent
api = runpy.run_path(str(root / "deadline_preview.py"))
P, D = api["P"], api["D"]


def states(plan, observe):
    return list(itertools.product(range(plan.length),
                                  (frozenset([0]), frozenset([1]), api["BOTH"]),
                                  (False, True) if observe else (False,)))


def transitions(plan, state, observe):
    g, viable, preview = state
    # Next generation can be present or missing, but cannot disappear if seen.
    for distance in (1, 2):
        active = viable
        if distance == 2:
            if preview:
                continue
            active = viable.difference(plan.routes(g+1, 0))
            if not active:
                continue
        for flag in ((False, True) if observe else (False,)):
            yield ((g+distance) % plan.length, active, flag), distance*P*plan.scale


def independent_values(plan, observe):
    # Start with no future constraint. Add one more transition per iteration.
    waits = dict.fromkeys(states(plan, observe), 0)
    for _ in range(len(waits)+1):
        updated = {}
        for state in waits:
            need = max(distance+waits[other]-plan.gap
                       for other, distance in transitions(plan, state, observe))
            updated[state] = max(0, need)
        if updated == waits:
            return waits
        waits = updated
    raise AssertionError("unresolved positive cycle")


class PreviewTests(unittest.TestCase):
    def test_all_states_and_legal_transitions(self):
        for rate, plan in api["plans"].items():
            for observe in (False, True):
                values = independent_values(plan, observe)
                for state, wait in values.items():
                    self.assertEqual(api["offset"](rate, *state), wait)
                    self.assertTrue(0 <= wait <= plan.buffer)
                    for other, distance in transitions(plan, state, observe):
                        self.assertTrue(0 < distance+values[other]-wait <= plan.gap)

    def test_deadline_boundary_and_future_invariance(self):
        reads = {i:i*P+D for i in range(80)}
        g = 1
        instant = g*P+D
        reads[g+1] = instant
        first, _ = api["schedule"](50, reads)
        self.assertEqual(first[g], instant*5)
        reads[g+1] += 1
        second, _ = api["schedule"](50, reads)
        self.assertEqual(second[g], (instant+15_000_000)*5)
        for i in range(g+2, 80):
            reads[i] = i*P
        third, _ = api["schedule"](50, reads)
        self.assertEqual(second[g], third[g])

    def test_path_disqualification_and_common_failure(self):
        d = api["Decision"](50)
        self.assertIsNone(d.commit(False, False))
        self.assertEqual(d.possible, {1})
        self.assertIsNone(d.commit(False, False))
        self.assertFalse(d.possible)
        self.assertIsNone(d.commit(True, True))

    def test_next_generation_cannot_disappear(self):
        d = api["Decision"](45)
        d.commit(True, True)
        self.assertRaises(ValueError, d.commit, False, False)

    def test_logged_input(self):
        rows = list(api["replay"](root/"buffered-mac.jsonl"))
        rows += list(api["replay"](root.parents[1]/"analysis"/"buffered-windows.jsonl"))
        self.assertEqual(len(rows), 40)
        for r in rows:
            if r["case"] == "common":
                self.assertEqual(r["rejected_at"], 24 if r["rate"] == 45 else 25)
            else:
                self.assertIsNone(r["rejected_at"])
                self.assertLess(r["preview"]["wait_sum_ticks"], r["blind"]["wait_sum_ticks"])


if __name__ == "__main__":
    unittest.main()
