import unittest
import lan_pose as lan


class LanPose(unittest.TestCase):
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
