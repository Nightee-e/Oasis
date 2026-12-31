from itertools import permutations
import unittest

import ingress_bound as b


class IngressBoundTests(unittest.TestCase):
    def test_waiting_at_previous_packet_includes_equal_launch_time(self):
        slots = [10,20,30,40,50]
        self.assertEqual(b.waiting(slots,1,50,10),3)
        self.assertEqual(b.waiting(slots,4,50,10),0)
        self.assertEqual(b.waiting(slots,0,50,10),0)

    def test_recovery_at_same_slot_both_stages(self):
        # Two jobs per 20 ns on a lane, 8 ns per stage, one 9 ns pause.
        self.assertEqual(b.recovery(9,8,20,2),(4,3,5))
        for stage in (0,1):
            pack = decode = 0
            for j,t in enumerate([0,9,20,29,40,49,60]):
                pack = max(t,pack)+8+9*(j==0 and stage==0)
                decode = max(t+8,pack,decode)+8+9*(j==0 and stage==1)
                if j%2==0:
                    self.assertEqual(decode-t-16,max(0,9-4*(j//2)))

    def test_wait_for_urgent_pair(self):
        jobs = [(0,90,0),(0,90,1),(1,23,2),(1,23,3)]
        fast,_ = b.schedule(jobs,[0,0],10,None)
        held,_ = b.schedule(jobs,[0,0],10,1)
        self.assertEqual([s for s,_ in held],[1,1,11,11])
        self.assertEqual([job[2] for _,job in held[:2]],[2,3])
        self.assertEqual(b.margin(fast,10),-7)
        self.assertEqual(b.margin(held,10),2)

    def test_capacity_bound_counts_both_stages(self):
        jobs = [(1,14,0),(1,13,1),(1,15,2),(0,80,3)]
        self.assertEqual(b.upper(jobs,1,15,4),(3,2))
        # All ways to put two jobs on each lane and choose their order.
        best = -100
        for order in permutations(jobs):
            slack = 100
            for lane in (order[:2],order[2:]):
                t = 0
                for release,due,_ in lane:
                    t = max(t,release)+4
                    slack = min(slack,due-t-4)
            best = max(best,slack)
        self.assertEqual(best,2)

    def test_do_not_idle_a_free_lane(self):
        jobs = [(0,10,0),(3,8,1),(3,9,2),(5,6,3)]
        plan,end = b.schedule(jobs,[0,0],2,None)
        self.assertEqual([s for s,_ in plan],[0,3,3,5])
        self.assertEqual(end,[5,7])
        self.assertEqual([job[2] for _,job in plan],[0,1,2,3])


if __name__=="__main__":
    unittest.main()
