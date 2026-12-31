import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
import lan_world as w


class WorldLink(unittest.TestCase):
    def test_retry_and_closed_target(self):
        key = bytes(range(32))
        calls = []
        def advance(i):
            calls.append(i)
            return dict(step=i,a=w.TICKS[i][0],b=w.TICKS[i][1])
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as a, socket.socket(
                socket.AF_INET,socket.SOCK_DGRAM) as b, ThreadPoolExecutor(1) as executor:
            for s in (a,b):
                s.bind(("127.0.0.1",0))
                s.settimeout(.1)
            a.connect(b.getsockname())
            b.connect(a.getsockname())
            host = executor.submit(w.serve,a,key,advance)
            observations = w.play(b,key)
            host.result(10)
        self.assertEqual(calls,[0,1,2,2,3,4,5])
        self.assertGreaterEqual(observations[2]["tries"],2)
        self.assertIsNone(observations[3]["b"])

    def test_reject_fake_health_only_confirmation(self):
        with self.assertRaises(ValueError):
            w.validate(3,dict(step=3,a=6,b=6))
        with self.assertRaises(ValueError):
            w.validate(4,dict(step=3,a=6,b=9))


if __name__=="__main__":
    unittest.main()
