import unittest
import lan_stage as s


class StagePlan(unittest.TestCase):
    def test_stage_runs(self):
        for mode,total in (("T",250),("D",400)):
            for fault in (0,1,2,3):
                live = s.stages(mode,fault)
                self.assertEqual(len(live),total-fault.bit_count()*(total//10))
                self.assertTrue(all(0<=t-g*25<25 for t,g,lane in live))
                self.assertEqual(len(set(g for t,g,lane in live)),
                                 160 if fault==3 else 185 if mode=="T" and fault else 200)

    def test_no_bonus_on_wrong_or_absent_notice(self):
        for epoch in range(40):
            for floor in (34,35):
                self.assertEqual(s.notice(epoch,floor)==(epoch,floor),epoch%5 in (0,4))
                self.assertNotEqual(s.notice(epoch,floor),(epoch,69-floor) if epoch%5!=3 else (epoch,floor))
        for turn in (1,2):
            for i,(mode,fault,floor) in enumerate(s.cases(turn)):
                self.assertEqual(len(s.poses(floor)),45)
                self.assertEqual(sum(base for t,base in s.poses(floor)),floor)
                self.assertIn((mode,fault,69-floor),s.cases(3-turn))

    def test_continuity(self):
        self.assertEqual(s.longest_missing({0,3,4,7},10),2)
        self.assertEqual(s.longest_missing(set(),200),200)
        self.assertEqual(s.longest_missing(set(range(200)),200),0)

    def test_cross_second_slot_uses_sampling_epoch(self):
        for turn in (1,2):
            jobs = s.plan(turn)
            sent = [t+s.NS if kind!="bonus" or epoch%5 in (0,4) else 0
                    for t,kind,epoch,floor in jobs]
            for row in s.summary(jobs,turn,s.NS,sent,sent,sent,{}):
                self.assertEqual(row["pose_sent"],[45]+[row["floor"]]*3+[45])
                self.assertEqual(row["pose_received"],sum(row["pose_sent"]))


if __name__=="__main__":
    unittest.main()
