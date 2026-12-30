"""Checks for the per-slot relay measurements, including late and absent samples."""
from pathlib import Path
import json
import runpy
import unittest

m = runpy.run_path(str(Path(__file__).with_name("relay_check.py")))


def example():
    # Eight slots sent together. The first two are due 1 and 2 ms after the call.
    events = []
    for i in range(96):
        t = i*10**9//60 + 7_000_000
        events.extend([[t,t+2_000_000,t+2_000_001] for _ in range(2)])
    return dict(case=3, trial=0, limit=1000000, span_ns=2000000000,
                meter=[[100000,0,0] for _ in range(9)], events=events)


class TestRelayCheck(unittest.TestCase):
    def test_constant_eight_slot_proxy(self):
        root = Path(__file__).resolve().parent
        costs = []
        for name in ("fast","limited"):
            rows = map(json.loads,(root/("relay-codec-"+name+".jsonl")).read_text().splitlines())
            for r in rows:
                if (r["case"],r["width"]) == (1,50):
                    self.assertEqual(m["inspect"](r)[0]["timely"],1536)
                    hub,*peers = r["meter"]
                    costs.extend([hub[0],sum(p[0] for p in peers)])
        self.assertEqual(len(costs),16)
        size = (max(costs)+95)//96  # ceiling of the largest directional trial mean
        self.assertEqual(size,811)
        p = runpy.run_path(str(root/"paired_slots.py"))
        b = runpy.run_path(str(root.parent/"research"/"visibility"/"bundle_bounds.py"))
        for ack,k,d,top,cert60,cert90 in ((64,1380,149,157,895,595),(6,1680,492,498,1087,725)):
            free = 125000000-10010*(160+ack)*25-11120*128
            p["verify"](p["generate"](ack,1,60,20833,size,k))
            self.assertEqual(b["groups"](10000,d,8),k)
            self.assertEqual(b["threshold"](10000,8,k),d)
            self.assertEqual(b["threshold"](10000,8,free//(60*size)),top)
            self.assertGreater(b["groups"](10000,top+1,8)*60*size,free)
            self.assertGreater(1250*90*size,free)
            for hz,budget,charge in ((60,20833,cert60),(90,13888,cert90)):
                p["verify"](p["generate"](ack,1,hz,budget,charge,1250))

    def test_format_pairs_are_crossed(self):
        order = m["codec_order"]()
        for case in (1,8,9,7):
            widths = [w for _,k,w in order if k==case]
            self.assertEqual(widths, [102,50,50,102]*2)
        self.assertEqual(len(order),32)

    def test_original_span_and_late_older_samples(self):
        ms = m["MS"]
        self.assertEqual(m["hold"]([]),1600*ms)
        trace = [(400*ms,310*ms),(900*ms,300*ms),(1300*ms,1100*ms)]
        self.assertEqual(m["hold"](trace),900*ms)
        self.assertEqual(m["hold"]([(200*ms,100*ms),(1601*ms,900*ms)]),1400*ms)

    def test_fresh_windows_include_missing_and_reordering(self):
        ms = m["MS"]
        self.assertEqual(m["coverage"]([]), (0,1500*ms))
        # [100,110), [105,130), [150,170), one stale and one future sample
        trace = [(105,100),(90,80),(150,140),(175,141),(1601,1599)]
        self.assertEqual(m["coverage"]([(r*ms,t*ms) for r,t in trace]), (50*ms,1430*ms))

    def test_rephasing_changes_only_sampling_order(self):
        for before,after in [(5,8),(6,9)]:
            self.assertEqual(m["groups"](before),m["groups"](after))
            times = [m["phase"](after,i) for i in range(8)]
            self.assertEqual(sorted(times), list(range(8)))
            for group in m["groups"](after):
                self.assertEqual(times[group[-1]]-times[group[0]],len(group)-1)

    def test_errors_retain_the_original_denominator(self):
        row = example()
        row["events"][0] = [9_000_000,None,None]
        row["events"][1][2] = None
        counts, timely = m["inspect"](row)
        self.assertEqual(counts["offered"], 1536)
        self.assertEqual(counts["received"], 1528)
        self.assertEqual(counts["ack"], 1520)
        self.assertEqual(counts["timely"], 191*7)
        self.assertEqual(counts["expired"], 1)
        self.assertEqual(timely, [0]+[191]*7)

    def test_group_shape(self):
        for i,n in enumerate([8,1,8,1,2,2,4,8]):
            groups = m["groups"](i)
            self.assertEqual(len(groups),n)
            self.assertEqual(sorted(sum(groups,[])),list(range(8)))
        self.assertEqual(m["groups"](5), [[0,2,4,6],[1,3,5,7]])

    def test_invalid_times_or_missing_group(self):
        for edit in (lambda e: e.pop(), lambda e: e[0].__setitem__(0,6_999_999),
                     lambda e: e[1].__setitem__(2,8_999_999),
                     lambda e: e[0].__setitem__(1,None)):
            row = example()
            edit(row["events"])
            with self.assertRaises(AssertionError):
                m["inspect"](row)


if __name__ == "__main__":
    unittest.main()
