"""Offline wire checks and two local authenticated datagram peers."""
import asyncio
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import portal_pose as p
except ModuleNotFoundError as exc:
    if __name__ == "__main__" or exc.name not in {"iroh", "nacl", "aiohttp"}:
        raise
    raise unittest.SkipTest("install the dependencies of portal_pose.py") from exc


def frame(room, seq):
    return dict(sequence=seq, head_hands=p.avatar(room, .32))


class Wire(unittest.TestCase):
    def test_guest_report(self):
        from portal_guest import check_report
        report = ("pixels 530 123822\nacross 0.32 -3.00 0.07 1.00 False\n"
                  "together 39.68 0.95 39.93 -1.00 True\npixels 0 0\ngone\n")
        self.assertEqual(check_report("\ufeff" + report.replace("\n", "\r\n"))["visible_pixels"], 530)
        self.assertTrue(check_report(report.replace("530", "31"))["gone"])
        walked = report.replace("0.95", "1.03")
        self.assertTrue(check_report(walked, walked=True)["gone"])
        with self.assertRaises(ValueError):
            check_report(walked)
        for z in ("nan", "0", "1.11"):
            with self.assertRaises(ValueError):
                check_report(report.replace("0.95", z), walked=True)
        for old, new in (("530", "30"), ("-1.00", "1.00"), ("0.07", "nan"),
                         ("True", "False"), ("39.68", "0.32"), ("gone", ""),
                         ("pixels 0 0", "pixels 1 0")):
            with self.assertRaises(ValueError):
                check_report(report.replace(old, new))

    def test_whitelist(self):
        original = frame(p.B, 2**63+1)
        body = p.encode(p.B, original)
        self.assertEqual(len(body), 93)
        self.assertEqual(body, p.encode(p.B, dict(original, sent_micros=41, source="other")))
        room, pose = p.decode(body)
        self.assertEqual(room, p.B)
        self.assertEqual(set(pose), {"sequence", "head_hands"})
        self.assertEqual(pose["sequence"], 2**63+1)
        for old, new in zip(original["head_hands"], pose["head_hands"]):
            for x, y in zip(old, new):
                self.assertAlmostEqual(x, y, places=5)

    def test_reject(self):
        body = p.encode(p.A, frame(p.A, 0))
        for data in (body[:-1], body+b"x", bytes([2])+body[1:], b"other",
                     p.PACKET.pack(1, 5, math.nan, *([0]*20))):
            with self.assertRaises(ValueError):
                p.decode(data)
        for n in (True, -1, 2**64):
            with self.assertRaises(ValueError):
                p.encode(p.A, frame(p.A, n))

    def test_core_transform_limits(self):
        for index, value in ((0, 1_000_001), (6, 0), (6, 1.01)):
            bad = frame(p.A, 2)
            bad["head_hands"][1][index] = value
            with self.assertRaises(ValueError):
                p.encode(p.A, bad)
            values = [x for part in bad["head_hands"] for x in part]
            with self.assertRaises(ValueError):
                p.decode(p.PACKET.pack(0, 2, *values))
        allowed = frame(p.A, 3)
        allowed["head_hands"][1][0] = -1_000_000
        p.decode(p.encode(p.A, allowed))


class Local(unittest.IsolatedAsyncioTestCase):
    async def test_different_application_cannot_use_this_connection(self):
        async with p.local_pair() as (left, right):
            for wire in left, right:
                with self.assertRaises(ValueError):
                    p.verify(*wire, alpn=b"oasis/hosted-world/1")
                p.verify(*wire)

    async def test_exit_is_explicit(self):
        async with p.local_pair() as (left, right):
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(p.wait_left(left[0]), .05)
            async with asyncio.timeout(5), asyncio.TaskGroup() as group:
                host = group.create_task(p.confirm_exit(right[0]))
                response = await p.wait_left(left[0])
                self.assertFalse(host.done())
                await p.confirm_gone(response)

    async def test_pair(self):
        for row in await p.smoke():
            self.assertEqual((row["sent"], row["received"], row["invalid"]), (1, 1, 0))

    async def test_identity_and_delayed_old_room(self):
        async with p.local_pair() as (left, right):
            with self.assertRaises(ValueError):
                p.verify(left[0], right[1], 0)
            with self.assertRaises(ValueError):
                p.verify(*left[:2], 1)
            events = []
            signal = asyncio.Event()
            stop = asyncio.Event()
            queue = asyncio.Queue(maxsize=1)

            def observe(room, pose):
                events.append((room, pose["sequence"]))
                signal.set()

            async with asyncio.timeout(5), asyncio.TaskGroup() as group:
                pump = group.create_task(p.exchange(*left, queue, observe, stop))
                for room, n in [(p.A, 1), (p.B, 3)]:
                    right[0].send_datagram(p.encode(room, frame(room, n)))
                    await signal.wait()
                    signal.clear()
                right[0].send_datagram(p.encode(p.A, frame(p.A, 2)))
                right[0].send_datagram(p.encode(p.B, frame(p.B, 3)))
                right[0].send_datagram(b"bad")
                right[0].send_datagram(p.encode(p.B, frame(p.B, 4)))
                await signal.wait()
                await queue.put((p.B, frame(p.B, 5)))
                await queue.put((p.A, frame(p.A, 4)))
                await queue.put((p.B, frame(p.B, 6)))
                for n in (5, 6):
                    room, pose = p.decode(await right[0].read_datagram())
                    self.assertEqual((room, pose["sequence"]), (p.B, n))
                stop.set()
            self.assertEqual(events, [(p.A, 1), (p.B, 3), (p.B, 4)])
            self.assertEqual(pump.result(), dict(sent=2, received=3, receive_stale=2,
                                                 send_stale=1, invalid=1))


if __name__ == "__main__":
    unittest.main()
