import csv
from pathlib import Path
import unittest

import bridge_cycle as bridge
import calendar_pairs as udp

HERE = Path(__file__).resolve().parent


def records(name):
    with (HERE/name).open(encoding="ascii", newline="") as f:
        return list(csv.DictReader(f))


class CalendarChangeTests(unittest.TestCase):
    def test_cyclic_loss(self):
        old = bytes([1]*89+[0])
        new = bytes([0]+[1]*89)
        row = bridge.balances(old, new, 89)
        self.assertEqual((len(row), min(row), row[0], row[-1]), (91, -1, 0, 0))
        self.assertEqual(min(bridge.balances(new, old, 89)), 0)

    def test_saved_profiles(self):
        scans = records("change-results.csv")
        self.assertEqual(len({(r["from"], r["to"]) for r in scans}), 38)
        cross = [r for r in scans if r["from"].split("-")[0] != r["to"].split("-")[0]]
        self.assertEqual(len(cross), 10)
        self.assertTrue(all(int(r["n0"]) == 0 for r in cross))
        for r in scans:
            self.assertTrue(int(r["exact"]) >= int(r["strict"]) >= int(r["timed_strict"])
                            >= int(r["n0"]) >= int(r["n18"]) >= int(r["n90"])
                            >= int(r["n450"]) >= int(r["n900"]))
        for method in ("peak", "stable"):
            for win in records("../../analysis/switch-" + method + ".csv"):
                gate = win["name"].split("-")[0]
                row, = [r for r in scans if (r["from"],r["to"]) == (gate+"-edf", gate+"-"+method)]
                self.assertEqual([row[k] for k in ("strict","exact","center","radius")],
                                 [win[k] for k in ("strict","exact","gate","radius")])

    def test_udp(self):
        rows = udp.read(HERE / "calendar-udp-mac.csv")
        saved = records("calendar-mac-summary.csv")
        self.assertEqual(list(udp.summarize(rows)), [[int(r[k]) for k in udp.FIELDS] for r in saved])
        for damaged in (rows[:-1], rows + rows[:1], [dict(rows[0],failed=1)] + rows[1:]):
            with self.assertRaises(ValueError):
                list(udp.summarize(damaged))


if __name__ == "__main__":
    unittest.main()
