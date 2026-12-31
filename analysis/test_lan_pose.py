import json
import unittest
import lan_pose as lan


class LanPose(unittest.TestCase):
    def test_class_window(self):
        segments = lan.series()
        self.assertEqual(len(segments),22)
        counts = {}
        for hz,policy,rows in segments[:18]:
            counts[hz,policy] = counts.get((hz,policy),0)+1
            self.assertEqual(len(rows),4*hz)
            self.assertTrue(all(a<b for a,b in zip(rows,rows[1:])))
            self.assertTrue(0<=min(rows)<max(rows)<4*lan.NS)
        self.assertEqual(counts,{(hz,w):3 for hz in (34,45,90) for w in ("plain","staged")})
        for hz,policy,rows in segments[18:]:
            self.assertEqual(hz,90)
            gap = int(policy.removeprefix("mute"))
            self.assertEqual(len(rows),360-gap)
            self.assertEqual(rows[135],(135+gap)*lan.NS//90)
        self.assertEqual(sum(len(rows) for _,_,rows in segments),5371)

    def test_two_independent_budgets(self):
        # A delayed launch followed by a quick reply still misses the planned deadline.
        ms = 1_000_000
        stats = lan.statistics([0,10*ms,20*ms,30*ms],[0,12*ms,21*ms,32*ms],
                               [8*ms,19*ms,0,41*ms],[ms,10*ms,0,32*ms])
        self.assertEqual((stats["ack"],stats["ack8"],stats["plan_ack8"]),(3,2,1))
        self.assertEqual((stats["received"],stats["gap_ns"]),(3,22*ms))

    def test_first_lan_observations(self):
        data = (lan.HERE/"lan-pose.jsonl").read_text("ascii")
        results = [json.loads(row) for row in data.splitlines()]
        self.assertEqual(len(results),6)
        for hz,n in ((34,136),(45,180),(90,360)):
            both = [r for r in results if r["hz"]==hz]
            self.assertEqual({r["role"] for r in both},{"mac","win"})
            for r in both:
                self.assertEqual((r["attempted"],r["received"],r["ack"]),(n,n,n))
                self.assertTrue(0<r["p50_ns"]<=r["p95_ns"]<=r["max_ns"])
                self.assertLessEqual(r["late95_ns"],r["late_max_ns"])
                self.assertNotIn("plan_ack8",r)
        self.assertEqual(sum(r["ack8"] for r in results),1317)

    def test_no_public_or_wildcard(self):
        for value in ("0.0.0.0","127.0.0.1","8.8.8.8","169.254.1.2","224.0.0.1","::1"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                lan.endpoint(value,50002)
        with self.assertRaises(ValueError):
            lan.endpoint("192.168.10.2",80)

    def test_packets(self):
        key = bytes(range(32))
        pose = lan.samples("win")[0]
        packet = lan.encode(key,b"W",b"D",2,pose)
        self.assertEqual(lan.read(key,b"W",packet),(b"D",2,pose))
        for data in (packet[:-1],packet+b"x",packet[:10]+bytes([packet[10]^1])+packet[11:],b""):
            self.assertIsNone(lan.read(key,b"W",data))
        self.assertIsNone(lan.read(key,b"M",packet))
        self.assertIsNone(lan.read(bytes(32),b"W",packet))

    def test_schedules(self):
        times = lan.schedule()
        self.assertEqual(len(times),676)
        self.assertTrue(all(a<b for a,b in zip(times,times[1:])))
        self.assertEqual(max(b-a for a,b in zip(times[136:315],times[137:316])),57885280)
        self.assertEqual([sum(t//4000000000==k for t in times) for k in range(3)],[136,180,360])


if __name__=="__main__":
    unittest.main()
