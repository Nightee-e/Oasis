"""Loopback-only tests for the desktop portal fixture."""
import asyncio
from contextlib import AsyncExitStack
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from aiohttp import ClientSession, ClientTimeout
except ModuleNotFoundError as exc:
    if __name__ == "__main__" or exc.name != "aiohttp":
        raise
    raise unittest.SkipTest("install aiohttp to run the portal fixture tests") from exc

from portal_fixture import A, B, Rooms, avatar, loopback, scripted_peer


def pose(seq, room=B, x=0.):
    return dict(instance=room, frame=dict(sequence=seq, sent_micros=seq*1000,
                                          head_hands=avatar(room, x)))


async def read_event(response, x):
    async with asyncio.timeout(2):
        while True:
            line = await response.content.readline()
            if not line:
                raise EOFError
            if not line.startswith(b"data: "):
                continue
            event = json.loads(line[6:])
            if abs(event["head_hands"][0][0] - x) < .00001:
                return event


class Portal(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stack = AsyncExitStack()
        self.addAsyncCleanup(self.stack.aclose)
        self.rooms = Rooms()
        ports = await self.stack.enter_async_context(loopback(self.rooms))
        self.urls = [f"http://127.0.0.1:{port}" for port in ports]
        self.actor = self.urls[2]
        self.client = await self.stack.enter_async_context(
            ClientSession(timeout=ClientTimeout(total=5)))

    async def stream(self, room):
        response = await self.stack.enter_async_context(self.client.get(
            self.actor + "/presence/stream", params={"instance": room, "engine": "unity"}))
        self.assertEqual(response.status, 200)
        self.assertEqual(response.content_type, "text/event-stream")
        return response

    async def publish(self, msg, status=200):
        async with self.client.post(self.actor + "/presence", json=msg) as response:
            self.assertEqual(response.status, status)
            if status == 200:
                self.assertEqual(await response.json(), {})

    async def test_endpoints(self):
        self.assertEqual(len(set(self.urls)), 3)
        for room, url in zip((A, B), self.urls):
            async with self.client.get(url + "/world") as resp:
                self.assertEqual(await resp.json(),
                                 {"tasks": {room: {"view": {"positions": [[0, 2, 0]]}}}})
        async with self.client.get(self.actor + "/health") as resp:
            self.assertEqual(await resp.json(), {})
        async with self.client.post(self.actor + "/presence/subscribe", json={}) as resp:
            self.assertEqual(await resp.json(), {})
        async with self.client.get(self.actor + "/presence/stream?instance=other&engine=unity") as resp:
            self.assertEqual(resp.status, 400)

    async def test_input_and_monotonicity(self):
        await self.publish({}, 400)
        await self.publish(pose(2, "other"), 400)
        bad = pose(3)
        bad["frame"]["head_hands"][0][0] = float("nan")
        await self.publish(bad, 400)
        self.assertEqual(self.rooms.rejected, 3)
        await self.publish(pose(5, A))
        await self.publish(pose(6, B))
        await self.publish(pose(5, A))
        self.assertEqual(self.rooms.posted, {A: 1, B: 1})
        self.assertEqual(self.rooms.local_updates.qsize(), 1)
        self.assertEqual(self.rooms.local_updates.get_nowait()[0], B)
        self.assertTrue(self.rooms.deliver(B, pose(6)["frame"]))
        self.assertFalse(self.rooms.deliver(A, pose(5, A)["frame"]))
        self.assertFalse(self.rooms.deliver(B, pose(6)["frame"]))
        self.assertEqual(self.rooms.emitted, {A: 0, B: 1})

    async def test_scripted_crossing_and_departure(self):
        await self.crossing(scripted_peer)

    async def test_loopback_transport_and_departure(self):
        try:
            from portal_guest import via_iroh
        except ModuleNotFoundError as exc:
            if exc.name not in {"iroh", "nacl"}:
                raise
            self.skipTest("install iroh and pynacl for the loopback transport")
        await self.crossing(via_iroh)

    async def crossing(self, peer_driver):
        a = await self.stream(A)
        async with asyncio.TaskGroup() as group:
            driver = group.create_task(peer_driver(self.rooms, .12, .08, .01))
            await asyncio.sleep(.02)
            self.assertEqual(self.rooms.emitted[A], 0)
            b = await self.stream(B)
            first = await read_event(a, 0)
            self.assertEqual(first["source"], "win")
            self.assertEqual(first["event"], "pose")
            self.assertEqual(first["instance"], A)
            for value, expected in zip(first["head_hands"][1][:3], [-.25, 1.35, -2.65]):
                self.assertAlmostEqual(value, expected, places=5)
            moved = await read_event(a, .32)
            await self.publish(pose(1, A, -.32))
            await self.publish(pose(2, B, -.25))
            await asyncio.sleep(.03)
            self.assertEqual(self.rooms.emitted[B], 0)
            await self.publish(pose(3, B, -.32))
            crossed = await read_event(b, -.32)
            self.assertEqual(crossed["instance"], B)
            self.assertGreater(crossed["sequence"], moved["sequence"])
            for value, expected in zip(crossed["head_hands"][0], [-.32, 1.6, .95, 0, 1, 0, 0]):
                self.assertAlmostEqual(value, expected, places=5)
            self.assertAlmostEqual(crossed["head_hands"][1][0], -.07)
            self.assertAlmostEqual(crossed["head_hands"][2][2], .60)
            await self.publish(pose(4, B, .32))
            await asyncio.wait_for(driver, 1)
            stopped = self.rooms.last_peer
            await asyncio.sleep(.04)
            self.assertEqual(stopped, self.rooms.last_peer)
            self.assertTrue(self.rooms.online.is_set())


if __name__ == "__main__":
    unittest.main()
