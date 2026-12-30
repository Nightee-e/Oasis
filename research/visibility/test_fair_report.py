import csv
import unittest

import fair_report as f


def read(path):
    with path.open(encoding="ascii",newline="") as file:
        return list(csv.DictReader(file))


class TestPriorities(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = read(f.HERE/"fair-summary.csv")
        cls.by = {tuple(row[k] for k in f.FIELDS[:5]):row for row in cls.results}

    def test_windows_control(self):
        self.assertEqual(len(self.results),238)
        self.assertEqual(len(self.by),238)
        self.assertEqual(list(self.results[0]),f.FIELDS)
        for r in read(f.WIN/"joint-summary.csv"):
            if r["case"]=="shift":
                continue
            key = tuple(r[k] for k in f.FIELDS[:4])
            for policy in ["base",*f.POLICIES]:
                if policy in ("ties","equal") and r["case"]!="flat":
                    continue
                result = self.by[key+(policy,)]
                for k in ("jobs","lost","late"):
                    self.assertEqual(result[k],r[k])
                self.assertEqual(sum(int(result[k]) for k in ("lost","late","queue_drop","done")),
                                 int(r["jobs"]))
                if policy=="base":
                    for k in ("queue_drop","done","worst","streak","empty","stale","worst_stale","max_gap"):
                        self.assertEqual(result[k],r[k])
                if policy in ("equal","ties"):
                    self.assertEqual(result["done"],r["done"])
                    self.assertEqual(int(r["fluid_short"]),596*(int(r["jobs"])-int(result["done"])))
                self.assertEqual(int(result["done"])-int(r["done"]),
                                 int(result["gained"])-int(result["lost_after"]))

    def test_equal_price_exchange(self):
        for rule,stale in [("base",160),("ties",48),("equal",0)]:
            r = self.by["two","1","3","flat",rule]
            self.assertEqual([int(r[k]) for k in ("queue_drop","stale","lost_after","gained")],
                             [13672,stale,0,0])

    def test_context_matters(self):
        r = self.by["two","1","3","sync","60"]
        self.assertEqual([int(r[k]) for k in ("streak","worst","queue_drop","more","less","stale")],
                         [1,702,64658,3231,5284,0])
        self.assertEqual(int(self.by["two","1","2","sync","51"]["stale"]),858)
        r = self.by["one","1","3","mixed","base"]
        self.assertEqual([int(r[k]) for k in ("ready_min","ready_run","streak")],[56,82,83])

    def test_pair_measurements(self):
        win = read(f.WIN/"fast-pairs.csv")
        for label in ("a","b"):
            mac = read(f.HERE/f"fast-pairs-mac-{label}.csv")
            self.assertEqual(len(mac),24)
            self.assertEqual(list(mac[0]),list(win[0]))
            for a,b in zip(mac,win):
                for k in ("lanes","service","trial","hz","charge","n"):
                    self.assertEqual(a[k],b[k])
                self.assertEqual(int(a["failed"])+int(a["duplicate"])+int(a["bad"]),0)
                self.assertEqual(a["n"],a["by_plan"])
                self.assertEqual(a["n"],a["received"])
                if a["hz"]=="90":
                    self.assertEqual(a["n"],a["ready_1ms"])
                    self.assertLessEqual(int(a["max_ns"]),1000000)
                    self.assertEqual(a["n"],a["fixed"])
            for lanes in ("1","2"):
                rows = [x for x in mac if x["lanes"]==lanes and x["service"]=="2"]
                self.assertEqual(sum(int(r["n"]) for r in rows),750000)

    def test_unlimited_capacity_reference(self):
        good = bytearray(90*1250)
        self.assertEqual(f.ideal(good),(0,0,900000,720,0,0,0,0,110))
        good[::1250] = bytes([64])*90
        self.assertEqual(f.ideal(good),(0,720,899280,0,720,1,72000,72000,110))
        good[0] = 62
        self.assertEqual(f.ideal(good),(0,712,899288,8,89,0,8*8802,8*8802,9072))


if __name__=="__main__":
    unittest.main()
