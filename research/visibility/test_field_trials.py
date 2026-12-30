import unittest
import field_trials as t


class TrialTest(unittest.TestCase):
    def test_counts(self):
        rows = t.f["rows"](t.ROOT/"fields-udp-mac.csv")
        t.validate(rows)
        self.assertEqual(sum(r["received"] for r in rows),1800000)
        for (plan,fast,miss_call,miss_decode,worst) in [
                (0,0,0,0,90),(0,1,0,0,90),(2,0,2013,119,88),(2,1,0,0,90)]:
            group = [r for r in rows if (r["adaptive"],r["fast"])==(plan,fast)]
            self.assertEqual(sum(r["miss_call"] for r in group),miss_call)
            self.assertEqual(sum(r["miss_decode"] for r in group),miss_decode)
            self.assertEqual(min(r["worst"] for r in group),worst)
            self.assertTrue(all((r["min_slack_ns"]<0)==(r["fixed"]<r["received"]) for r in group))
        rows[0]["last_start_ns"] = 1
        with self.assertRaises(ValueError):
            t.validate(rows)

    def test_reference_pairs(self):
        data = t.f["rows"](t.ROOT/"fields-mac.csv")
        self.assertEqual(len(data),16)
        for i in range(8):
            pair = data[i*2:i*2+2]
            self.assertEqual([(r["trial"],r["fast"]) for r in pair],[(i,i%2),(i,1-i%2)])
            self.assertTrue(all(r["count"]==100000 and min(r["pack_ns"],r["unpack_ns"])>0
                                for r in pair))


if __name__=="__main__":
    unittest.main()
