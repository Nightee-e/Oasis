from pathlib import Path
import unittest

import progress_pairs as p


class ProgressTests(unittest.TestCase):
    def test_transition_counts_match_both_margins_and_matched_ids(self):
        base = dict(zip(p.STAGES,[2,0,0,3,0,0,0,5]))
        moved = dict(base,absent=1,skipped=2,main8=7,gain8=3,drop8=1)
        for field in p.CROSS:
            moved[field] = 0
        moved.update(x_0_7=2,x_3_3=2,x_3_7=1,x_7_0=1,x_7_7=4)
        p.verify_transitions(base,moved)
        for bad in (dict(gain8=2),dict(drop8=0),dict(x_0_7=1,x_3_7=2),
                    dict(x_7_0=0,x_7_3=1)):
            with self.assertRaises(ValueError):
                p.verify_transitions(base,dict(moved,**bad))

    def test_both_ingress_orders_skip_late_arrivals(self):
        rows = p.read(Path(__file__).with_name("prune-full-windows.csv"))
        for row in rows:
            row["rerouted"] = row["mode"]*(232848,231568)[row["prep"]]
        with self.assertRaisesRegex(ValueError,"skips"):
            p.audit(rows)

    def test_ingress_paths_and_measurement_stay_paired(self):
        for kind in ("full","access"):
            rows = p.read(Path(__file__).with_name("ingress-"+kind+"-windows.csv"))
            self.assertEqual(len(p.audit(rows)),12)
            for index,field,value in ((1,"rerouted",0),(0,"rerouted",1),(1,"rerouted",231568),
                                      (0,"pack_gap_ns",0),(0,"w_packed_late",91)):
                altered = list(rows)
                altered[index] = dict(rows[index],**{field:value})
                with self.subTest(field=field),self.assertRaises(ValueError):
                    p.audit(altered)

    def test_deliberate_skips_cannot_count_as_success_or_network_loss(self):
        for kind in ("full","access"):
            path = Path(__file__).with_name("prune-"+kind+"-windows.csv")
            rows = p.read(path)
            self.assertEqual(len(p.audit(rows)),12)
            for field in ("cut_required","cut_optional","queued_late","in_pack_late",
                          "before_late","after_pack_loss","source_missing","pack_max_ns"):
                with self.subTest(field=field),self.assertRaises(ValueError):
                    value = 0 if field=="pack_max_ns" else 10**8
                    p.audit([rows[0],dict(rows[1],**{field:value}),*rows[2:]])

    def test_separate_elapsed_bounds_and_censored_edges(self):
        p.interval(1,11_111_111)
        p.interval(91,1_012_000_000)
        for frames,ns in ((1,0),(0,1),(1,19_111_112),(2,14_222_222)):
            with self.assertRaises(ValueError):
                p.interval(frames,ns)

    def test_observations_and_bad_counts(self):
        for kind in ("full","access"):
            path = Path(__file__).with_name("progress-"+kind+"-windows.csv")
            rows = p.read(path)
            self.assertEqual(len(p.audit(rows)),12)
            off,on = rows[:2]
            for field in ("partial","w_timely","source_failed","w_packed_late","pack_gap_ns",
                          "miss_first","miss_len","miss_span_ns","miss_timely","gap_after",
                          "gap_ns","after_pack","miss_after_pack"):
                with self.subTest(kind=kind,field=field),self.assertRaises(ValueError):
                    p.audit([dict(off,**{field:10**12}),on,*rows[2:]])
            for field in ("packed_late","miss_packed_late","w_after_pack"):
                with self.subTest(field=field),self.assertRaises(ValueError):
                    p.audit([off,dict(on,**{field:on[field]+1}),*rows[2:]])


if __name__=="__main__":
    unittest.main()
