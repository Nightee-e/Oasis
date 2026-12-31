import unittest
import reserve_one as r
from epoch_check import floor


class Reserve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plans,cls.phase = r.make()

    def test_immutable_common_rows(self):
        a,f,b = self.plans
        self.assertLessEqual(set(b),set(a)&set(f))
        self.assertEqual({x for x in a if x[1]!="pose"},{x for x in f if x[1]!="pose"})
        self.assertEqual(len(a)-len(f),550)
        self.assertEqual(len(f)-len(b),12500)
        for plan,high,low in ((a,80,35),(f,45,45),(b,35,35)):
            seen = [set() for _ in range(1250)]
            for t,k,g,n,size,at,due in plan:
                if k!="pose":
                    continue
                c = at//100000000
                self.assertEqual(at,(100*c+16+25*(g%4))*1000000+9*self.phase[g])
                self.assertGreaterEqual(t-at,9000000)
                self.assertGreaterEqual(due-t-596*72,9000000)
                self.assertNotIn(c,seen[g])
                seen[g].add(c)
            self.assertEqual(list(map(len,seen)),[high]*290+[low]*960)

    def test_rolling_floor_and_two_loss_counterexample(self):
        masks = []
        for plan in self.plans:
            samples = [0]*1250
            for t,k,g,n,size,at,due in plan:
                if k=="pose":
                    samples[g] |= 1<<(at//100000000)
            masks.append(samples)
        for a,f,b in zip(*masks):
            self.assertEqual(a & f & b,b)
            self.assertEqual(b.bit_count(),35)
        fixed = [i for i in range(540) if masks[2][0]>>(i%90)&1]
        self.assertEqual(floor(fixed),35)
        for i in range(35):
            self.assertEqual(floor(fixed[:i]+fixed[i+1:]),34)
        # Miss the last base of one second and the first of the next.
        self.assertEqual(floor(fixed[:34]+fixed[36:]),33)
        self.assertEqual(floor(fixed[:-1]),34)

    def test_competing_slots(self):
        a,f,_ = self.plans
        starts = lambda p,g:{t for t,k,i,*_ in p if k=="pose" and i==g}
        self.assertTrue(starts(a,0)&starts(f,312))
        self.assertFalse(starts(a,0)&starts(a,312))
        self.assertFalse(starts(f,0)&starts(f,312))


if __name__=="__main__":
    unittest.main()
