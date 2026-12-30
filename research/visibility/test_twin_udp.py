"""Synthetic acceptance checks for twin_udp.py. Opens no sockets."""
import runpy
import unittest
from pathlib import Path

api = runpy.run_path(str(Path(__file__).with_name("twin_udp.py")))
score = api["score"]
MS = 1_000_000


def fixture(mode="dual", case="clear", first=0, offsets=None, slip=0):
    # Independent oracle: fixed logical 1 ms propagation per hop.
    generated, hops, arrivals = [], [], []
    for i in range(-8, 80):
        gen = max(0, slip - i*25*MS) if i >= 0 else 0
        generated.append(gen)
        row = [None, None]
        for p in (0, 1):
            if mode == "alternate" and (i + first) % 2 != p:
                continue
            halt = 24 <= i <= 39 and case in ("common", ("stop_A", "stop_B")[p])
            hold = 0
            if case == "hold" and p == first:
                hold = {16: 36, 48: 65, 64: 36}.get(i, 0)
            forward = gen + (1 + hold) * MS
            row[p] = [gen, gen + MS, None if halt else forward, []]
            if not halt:
                elapsed = (offsets or {}).get(i, forward + MS)
                arrivals.append((i*25*MS + elapsed, i, p, elapsed))
        hops.append(row)
    for rank, (_, i, p, elapsed) in enumerate(sorted(arrivals)):
        hops[i+8][p][3].append([elapsed, rank])
    return generated, hops


class TwinTests(unittest.TestCase):
    def check(self, mode="dual", case="clear", first=0, **kwargs):
        return score(first, case, mode, *fixture(mode, case, first, **kwargs))

    def test_clear(self):
        self.assertEqual(len(set(api["plan"]())), 20)
        messages = list(api["source"]())
        self.assertEqual(messages, list(api["source"]()))
        self.assertEqual(len(set(messages)), 88)
        self.assertTrue(all(len(d) == 160 for d in messages))
        for mode, size, duplicates in (("dual", 51200, 80), ("alternate", 25600, 0)):
            x = self.check(mode)
            self.assertEqual((x["payload_bytes"], x["duplicates"]), (size, duplicates))
            self.assertEqual((x["applications"], x["on_time"]), (80, 80))
            self.assertTrue(x["service_ok"])

    def test_one_or_two_stops(self):
        for first in (0, 1):
            for case in ("stop_A", "stop_B"):
                a = self.check("alternate", case, first)
                self.assertEqual((a["unseen"], a["missed_pairs"], a["longest_missed"]), (8, 0, 1))
                self.assertEqual(a["max_update_gap_ns"], 50 * MS)
                self.assertTrue(a["service_ok"])
                b = self.check("dual", case, first)
                self.assertEqual((b["on_time"], b["duplicates"]), (80, 64))
            for mode in ("dual", "alternate"):
                x = self.check(mode, "common", first)
                self.assertEqual((x["missed_pairs"], x["unseen"]), (15, 16))
                self.assertEqual(x["max_update_gap_ns"], 425 * MS)
                self.assertFalse(x["service_ok"])

    def test_late_and_reordered(self):
        for first in (0, 1):
            a = self.check("alternate", "hold", first)
            self.assertEqual((a["on_time"], a["applications"], a["reordered_first"]), (79, 77, 3))
            self.assertEqual((a["late_first"], a["stale_on_time"]), (1, 2))
            self.assertTrue(a["service_ok"])
            b = self.check("dual", "hold", first)
            self.assertEqual((b["late_first"], b["late_copies"], b["applications"]), (0, 1, 80))
        x = self.check(offsets={6: 38 * MS})
        self.assertEqual((x["stale_on_time"], x["applications"]), (1, 80))

    def test_deadline_and_age(self):
        a = self.check("alternate", offsets={0: 50 * MS, 1: 50 * MS + 1})
        self.assertEqual((a["on_time"], a["late_first"]), (79, 1))
        b = self.check(slip=49*MS)
        self.assertFalse(b["service_ok"])
        self.assertEqual((b["late_first"], b["max_generation_slip_ns"]), (1, 49*MS))
        x = self.check()
        self.assertEqual((x["peak_actual_age_ns"], x["final_actual_age_ns"]), (75*MS, 50*MS))

    def test_missing_head_tail_and_invalid_trace(self):
        gen, rows = fixture("alternate")
        for i in (0, 79):
            rows[i+8][i%2][3].clear()
        for n, row in enumerate(rows):
            for lane in row:
                if lane and lane[3] and n > 8:
                    lane[3][0][1] -= 1
        x = score(0, "clear", "alternate", gen, rows)
        self.assertEqual((x["head_ns"], x["tail_ns"]), (27*MS, 73*MS))
        self.assertEqual(x["missed_pairs"], 0)
        self.assertRaises(ValueError, score, 0, "clear", "alternate", gen, rows[:-1])
        self.assertRaises(ValueError, score, 0, "clear", "dual", gen, rows)
        gen[12] = MS
        self.assertRaises(ValueError, score, 0, "clear", "alternate", gen, rows)


if __name__ == "__main__":
    unittest.main()
