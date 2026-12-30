import unittest

import sample_cuts as s
import replay_samples as replay


class TestSamples(unittest.TestCase):
    def test_continuous_upper(self):
        cases = [(64,0,2564,2,5128), (64,1,1658,1,1658),
                 (6,0,5695,5,28477), (6,1,5539,10,55391)]
        for reply,delay,k,repeats,total in cases:
            limit, arcs = s.bound("D",reply,delay)
            self.assertEqual(limit,k)
            self.assertEqual(sum(a.cap for a in arcs),total)
            self.assertEqual(sum(a.shifts for a in arcs),repeats)
            self.assertEqual([a.b for a in arcs], [a.a for a in arcs[1:]+arcs[:1]])
            self.assertGreater((k+1)*repeats,total)
            # A direct count on each of the 50 half-open residue bins.
            coverage = [0]*50
            for arc in arcs:
                if arc.start >= 0:
                    for i in range(3*(arc.start-delay),3*(arc.end-8)):
                        coverage[i%50] += 1
            self.assertEqual(min(coverage),repeats)
        for reply,expected in ((6,8545),(64,7033)):
            for j in (0,1):
                self.assertEqual(s.bound("T",reply,j)[0],expected)

    def test_grid_loss(self):
        jobs = s.setup("D",6,1)[1]
        forced = sum(j.work for j in jobs for epoch in (0,500)
                     if 476 <= epoch+j.release and epoch+j.deadline <= 549)
        self.assertEqual(forced,5624980)
        self.assertEqual((220*125000-3*forced)//(3*160*4),5533)
        self.assertEqual(s.phases(6,1,1)[0],5533)

    def test_regenerate_and_replay(self):
        for row in replay.read():
            fee, delay, q = row["reply"],row["delay"],row["q"]
            optimum, generated = s.phases(fee,delay,len(q)//50)
            self.assertEqual(optimum,s.bound("D",fee,delay)[0])
            self.assertEqual(q,generated)
            self.assertEqual(sum(q),optimum)
            laps,counts,slack = replay.replay(**row)
            self.assertLessEqual(laps,2)
            self.assertEqual(counts,dict(friend=30*optimum,stage=200200,
                                         reply=200200,feedback=11240))
            self.assertEqual(min(slack.values()),0)

    def test_negative_controls(self):
        for row in replay.read():
            k = sum(row["q"])
            with self.assertRaisesRegex(ValueError,"late"):
                replay.replay(row["reply"],row["delay"],[k+1]+[0]*49)
        with self.assertRaisesRegex(ValueError,"phase counts"):
            replay.replay(6,1,[-1]*50)

    def test_last_ready_sample_is_in_the_same_shifted_cycle(self):
        row = next(r for r in replay.read() if r["reply"] == 6 and r["delay"] == 1)
        jobs = replay.workload(**row)
        self.assertTrue(all(0 <= ready < replay.CYCLE for ready,*_ in jobs))
        ready,deadline,_,_,kind = jobs[-1]
        self.assertEqual(kind, "friend")
        self.assertEqual(ready, replay.CYCLE-replay.MS//6)
        self.assertEqual(deadline-ready, 7*replay.MS)


if __name__ == "__main__":
    unittest.main()
