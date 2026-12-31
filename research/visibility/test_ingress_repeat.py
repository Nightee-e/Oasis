"""Direct serial clocks with independent pause positions, including boundary cases."""
from itertools import product
from pathlib import Path
from runpy import run_path
import unittest

mod = run_path(str(Path(__file__).with_name("ingress_repeat.py")))
allowance, Task, replay = (mod[k] for k in ("allowance", "Task", "replay"))


def patterns(n, separation):
    for bits in product((False, True), repeat=n):
        positions = [i for i, x in enumerate(bits) if x]
        if all(b - a >= separation for a, b in zip(positions, positions[1:])):
            yield bits


def direct(starts, h, q, a, b):
    first = second = 0
    delays = []
    for i, s in enumerate(starts):
        first = max(first, s) + h + q * a[i]
        second = max(first, second) + h + q * b[i]
        delays.append(second - s - 2 * h)
    return delays


class Repeat(unittest.TestCase):
    def test_all_admissible_positions(self):
        # Alternating busy and idle intervals. Some pauses move across period edges.
        starts = [15 * k + r for k in range(3) for r in (0, 4, 11)]
        for distance in (1, 2):
            choices = list(patterns(len(starts), distance * 3))
            for stages in (1, 2):
                for slack in (1, 4, 8, 11):
                    q = allowance(slack, 3, 15, 4, distance, stages)
                    for a, b in product(choices, choices if stages == 2 else [[0] * 9]):
                        self.assertLessEqual(max(direct(starts, 4, q, a, b)), slack)

    def test_next_integer_fails(self):
        starts = [15 * k + r for k in range(40) for r in (0, 4, 11)]
        for distance, stages, slack in product((1, 2), (1, 2), (3, 6, 14)):
            q = allowance(slack, 3, 15, 4, distance, stages) + 1
            a = [int(i % (3 * distance) == 0) for i in range(len(starts))]
            b = a if stages == 2 else [0] * len(a)
            self.assertGreater(max(direct(starts, 4, q, a, b)), slack)

    def test_one_nanosecond_over(self):
        for stages, cap in ((1, 17724), (2, 17751)):
            q = 3_000_000 // stages
            for delta in (0, 1):
                limit = allowance(3_172_040, 56250, 10**9, cap + delta, 1, stages)
                self.assertEqual(limit >= q, delta == 0)

    def test_optional_guard_and_real_cut(self):
        tasks = [Task(1, 4, 0, 1, 4), Task(5, 8, 90, 3, 9),
                 Task(9, 12, 180, 2, 12), Task(13, 16, 270, 0, 0)]
        self.assertEqual(replay(tasks, 1, 1, 2, 0, -1), (1, 0, 0, 0, 1, 0, 3))
        self.assertEqual(replay(tasks, 1, 1, 3, 0, -1), (1, 0, 0, 0, 2, 1, 3))

    def test_invalid_clock(self):
        for args in ((0, 3, 8, 3, 1, 1), (-1, 1, 1, 1, 1, 1), (0, 1, 1, 1, 1, 3)):
            with self.assertRaises(ValueError):
                allowance(*args)


if __name__ == "__main__":
    unittest.main()
