import unittest
import exit_pairs_mac as e


class PairedExit(unittest.TestCase):
    def setUp(self):
        self.clock=e.read(e.HERE/"exit-clock-mac.csv")
        self.udp=e.read(e.HERE/"exit-udp-mac.csv")

    def test_full_set(self):
        rows=list(e.summarize(self.clock,self.udp))
        self.assertEqual(len(rows),16)
        self.assertEqual([dict(zip(e.FIELDS,row)) for row in rows],
                         e.read(e.HERE/"exit-pairs-mac.csv"))
        for a,b in zip(rows[::2],rows[1::2]):
            self.assertEqual(a[:3],b[:3])
            self.assertEqual((a[3],b[3]),(1,2))
            self.assertEqual(a[4:6],b[4:6])

    def test_reject_double_counting_or_mixing_senders(self):
        for k in ("selected","in_time","failed","lanes","trial"):
            bad=[dict(r) for r in self.udp]
            bad[0][k]+=1
            with self.assertRaises(ValueError):
                list(e.summarize(self.clock,bad))
        with self.assertRaises(ValueError):
            list(e.summarize(self.clock[:-1],self.udp))
        with self.assertRaises(ValueError):
            list(e.summarize(self.clock,self.udp[::-1]))


if __name__=="__main__":
    unittest.main()
