import unittest

import shared_egress as e


def reference(region, mode, response, phase, k, guard_us=0):
    """Fixed integral phase. Enumerate release-to-deadline windows without modular exclusion."""
    p, s, f = e.load(region, mode, response)
    records = []
    for period, shift, jobs in ((p, 0, s), (e.FEEDBACK_PERIOD, phase*3, f)):
        for j in jobs:
            for t in range((shift+j.phase) % period, 2*e.SECOND+60, period):
                records.append((t, t+j.deadline, j.cost))
    # All relative deadlines of non-friend jobs are <= 20 ms.
    # 1 s is a common period for all four traffic types.
    points = sorted({a for a, _, _ in records if a < e.SECOND})
    for left in points:
        changes = {}
        for release, due, size in records:
            if release >= left and due <= left+e.SECOND+60:
                changes[due-left] = changes.get(due-left, 0)+size
        for t in range(24, e.SECOND+61, 50):
            changes[t] = changes.get(t, 0)+k*160
        total = 0
        for t in sorted(changes):
            total += changes[t]
            busy = 160 if t < 60 else 0
            if (total+busy)*3 > 125000*t - 375*guard_us:
                return False
    return True


class EgressTests(unittest.TestCase):
    def test_envelope_matches_interval_oracle(self):
        for p, jobs in [(120, e.load(10, "T",64)[1]), (1500, e.load(2, "D",6)[2])]:
            fn = e.envelope(p, jobs)
            for w in (0, 30, 49, 60, 74, 124, 1499, 1500, 3100):
                brute = max(sum(e.at_width(p, jobs, x, w).values()) for x in range(p))
                self.assertEqual(fn(w)[0], brute)

    def test_open_arcs_keep_equality(self):
        self.assertEqual(e.subtract_open([(0,10)], 1, 8, 10), [(0,1),(8,10)])
        self.assertEqual(e.subtract_open([(0,10)], 9, 11, 10), [(1,9)])
        self.assertEqual(e.subtract_open([(0,10)], 9, 19, 10), [(9,9)])
        self.assertEqual(e.subtract_open([(0,10)], 1, 12, 10), [])

    def test_arbitrary_phase(self):
        for mode, reply, k in [("T",6,5820),("D",6,3239),("T",64,4995),("D",64,-1)]:
            lo, hi, rows = e.global_limit(mode, reply)
            self.assertEqual(sum(n for _, n, _, _ in rows), 1_000_000)
            self.assertEqual((lo.limit,hi.limit), (k,k))

    def test_common_offset(self):
        expected = [
            ("T",6,0,6249,(12.186288,16.23536)), ("T",64,0,5515,(12.395712,16.0032)),
            ("D",6,0,4128,(6.42096,18.57904)), ("D",64,0,1611,(2.56,22.44)),
            ("T",6,1000,5467,(9.698288,17.23728)), ("T",64,1000,5030,(12.154112,16.2448)),
            ("D",6,1000,3868,(6.75536,18.24464)), ("D",64,1000,829,(2.55904,22.44096))]
        for mode, reply, margin, k, limits in expected:
            ranges = e.allowed(mode, reply, k, guard_us=margin)
            self.assertEqual(e.ms_ranges(ranges), [limits])
            self.assertTrue(limits[0] <= 14 <= limits[1])
            self.assertFalse(e.allowed(mode, reply, k+1, guard_us=margin))
            # With non-preemptive blocking ignored some T rows have a one-flow gap.
            gap = mode == "T" and (reply == 6 or margin == 1000)
            self.assertEqual(bool(e.allowed(mode, reply, k+1, False, guard_us=margin)), gap)
            if gap:
                self.assertFalse(e.allowed(mode, reply, k+2, False, guard_us=margin))

    def test_known_offsets_independent_oracle(self):
        for mode, reply, offset, flows, guard, ok in [
                ("D",64,0,0,0,False), ("D",64,14,1611,0,True), ("D",64,14,1612,0,False),
                ("T",64,14,5515,0,True), ("T",64,14,5516,0,False), ("T",64,0,4996,0,False),
                ("D",6,14,4129,0,False), ("T",64,14,5030,1000,True)]:
            self.assertEqual(reference(2, mode, reply, offset, flows, guard), ok)

    def test_charge_conservation(self):
        shape = list(e.pipeline["equivalent_regions"]())
        self.assertEqual(len(shape), 13)
        for mode, hz in (("T",50),("D",80)):
            stage = back = reports = 0
            for r, weight in shape:
                p, jobs, f = e.load(r, mode, 64)
                stage += weight*sum(j.count for j in jobs if j.kind=="stage")*(e.SECOND//p)
                back += weight*sum(j.count for j in jobs if j.kind=="back")*(e.SECOND//p)
                reports += weight*sum(j.count for j in f)
            self.assertEqual(stage, 5_000_949_999*hz)
            self.assertEqual(back, stage)
            self.assertEqual(reports, 5_000_949_999*2)

    def test_port_directions(self):
        p, s, f = e.load(2, "T", 64, incoming=True)
        work = e.at_width(p, s, 482*3, 60*3)
        self.assertEqual((work["stage"], work["back"]), (2401600, 929280))
        self.assertEqual(sum(e.at_width(1500, f, (482-14)*3, 60*3).values()), 640000)
        self.assertEqual(sum(e.at_width(p, s, 2*3, 25*3).values()), 1088640)
        self.assertEqual(e.ms_ranges(e.allowed("T", 64, 5514, incoming=True)), [(12.38624,16.00576)])
        self.assertFalse(e.allowed("T", 64, 5515, blocking=False, incoming=True))
        for mode, ack, k, reserve in [("T",6,6249,5467), ("T",64,5514,5030),
                                       ("D",6,4128,3868), ("D",64,1611,829)]:
            for guard, n in ((0,k), (1000,reserve)):
                intervals = e.allowed(mode, ack, n, guard_us=guard, incoming=True)
                self.assertTrue(any(a <= 14*e.PER_MS <= b for a,b in intervals))
                self.assertFalse(e.allowed(mode, ack, n+1, guard_us=guard, incoming=True))


if __name__ == "__main__":
    unittest.main()
