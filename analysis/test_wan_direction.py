"""Check the direction bound against constructed timelines with known truth."""
import json
from pathlib import Path
import random
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wan_direction import ack_variation_floor, rows


class Direction(unittest.TestCase):
    def test_paired(self):
        self.assertEqual([r["ack_leg_floor_us_at_zero_uncertainty"] for r in rows()],
                         [1239150, 0, 1508136, 515631])

    def test_timelines(self):
        rng = random.Random(815)
        for _ in range(500):
            launch = [rng.randrange(-1000, 2000) for _ in range(76)]
            outbound = [rng.randrange(10000, 60000) for _ in launch]
            inbound = [rng.randrange(60000, 90000) for _ in launch]
            inbound[60] += 160000
            offset = [rng.randrange(40000000, 40000501) for _ in launch]
            read = [x+y+z for x, y, z in zip(launch, outbound, offset)]
            rtt = [x+y for x, y in zip(outbound, inbound)]
            phases = [dict(hz="2a", sent=8, ack=8, launch_p95_us=max(launch[:8]),
                           rtt_us=[sorted(rtt[:8])[3], max(rtt[:8]), max(rtt[:8])]),
                      dict(ack=68, rtt_us=[None, None, max(rtt[8:])])]
            low = ack_variation_floor(phases, max(read)-min(read), 1000, 500)
            self.assertLessEqual(low, max(inbound)-min(inbound))
            self.assertGreater(low, 0)
            self.assertEqual(ack_variation_floor(phases, max(read)-min(read),
                                                 1000, 500+low), 0)
            phases[0]["sent"] = 20
            with self.assertRaises(ValueError):
                ack_variation_floor(phases, 0)

    def test_local_controls(self):
        for prefix, peak, longest in (("", 1303, 1487), ("thread-", 6545, 1849),
                                      ("again-", 1353, 2072)):
            phases = self.control_group(prefix)
            self.assertEqual(max(p["launch_p95_us"] for p in phases), peak)
            self.assertEqual(max(p["rtt_us"][2] for p in phases), longest)

    def control_group(self, prefix):
        phases = []
        for name, n in (("fast", 177), ("slow", 76)):
            text = (HERE / f"wan-loop-{prefix}{name}-mac.jsonl").read_text("utf-8")
            endpoints = [json.loads(line) for line in text.splitlines()]
            self.assertEqual(len(endpoints), 2)
            self.assertEqual({r["role"] for r in endpoints}, {"mac", "win"})
            for r in endpoints:
                self.assertEqual(r["scope"], "mac-loopback")
                self.assertEqual((r["invalid"], r["duplicates"]), (0, 0))
                self.assertEqual(sum(x["sent"] for x in r["phases"]), n)
                for p in r["phases"]:
                    phases.append(p)
                    for key in ("received", "ack", "slot_ack_8ms", "slot_ack_50ms"):
                        self.assertEqual(p[key], p["sent"])
                    self.assertEqual(p["send_path"], {"ip": p["sent"]})
                    self.assertEqual(p["ack_path"], {"ip": p["ack"]})
        return phases


if __name__ == "__main__":
    unittest.main()
