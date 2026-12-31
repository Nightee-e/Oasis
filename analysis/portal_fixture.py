# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp==3.14.5"]
# ///
"""Local two-room HTTP/SSE fixture. No Core, WAN connection or external bind."""
import argparse
import asyncio
from contextlib import asynccontextmanager, AsyncExitStack, suppress
import json
from pathlib import Path

from aiohttp import web


A, B = "oasis-a", "oasis-b"
LOOPBACK = "127.0.0.1"


def world(room):
    async def read(request):
        return web.json_response({"tasks": {room: {"view": {"positions": [[0, 2, 0]]}}}})

    app = web.Application()
    app.router.add_get("/world", read)
    return app


def validate(room, frame):
    if room not in (A, B) or not isinstance(frame, dict):
        raise ValueError("room/frame")
    seq = frame.get("sequence")
    pose = frame.get("head_hands")
    if type(seq) is not int or seq < 0:
        raise ValueError("sequence")
    if not isinstance(pose, list) or len(pose) != 3:
        raise ValueError("head and two hands")
    for part in pose:
        if (not isinstance(part, list) or len(part) != 7 or
                any(type(x) not in (int, float) or not -1e6 <= x <= 1e6 for x in part) or
                abs(sum(x*x for x in part[3:]) - 1) > .01):
            raise ValueError("invalid transform")
    return seq, pose


class Rooms:
    """Expose local publications to a driver and feed one peer into both streams."""

    def __init__(self, peer="win"):
        self.peer = peer
        self.listeners = {A: set(), B: set()}
        self.online = asyncio.Event()
        self.closed = asyncio.Event()
        self.local_updates = asyncio.Queue(maxsize=1)
        self.last_peer = self.last_local = -1
        self.posted = {A: 0, B: 0}
        self.emitted = {A: 0, B: 0}
        self.rejected = 0

    @staticmethod
    def latest(queue, value):
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(value)

    def deliver(self, room, frame):
        seq, pose = validate(room, frame)
        if seq <= self.last_peer:
            return False
        self.last_peer = seq
        payload = dict(event="pose", instance=room, source=self.peer,
                       sequence=seq, head_hands=pose)
        data = ("data: " + json.dumps(payload, separators=(",", ":")) + "\n\n").encode()
        for queue in self.listeners[room]:
            self.latest(queue, data)
        self.emitted[room] += 1
        return True

    async def publish(self, request):
        try:
            msg = await request.json()
            if not isinstance(msg, dict):
                raise ValueError("publication")
            room, frame = msg.get("instance"), msg.get("frame")
            seq, _ = validate(room, frame)
            if type(frame.get("sent_micros")) is not int or frame["sent_micros"] < 0:
                raise ValueError("sent_micros")
        except (ValueError, OverflowError, RecursionError):
            self.rejected += 1
            raise web.HTTPBadRequest(text="invalid presence") from None
        if seq > self.last_local:
            self.last_local = seq
            self.posted[room] += 1
            self.latest(self.local_updates, (room, frame))
        return web.json_response({})

    async def stream(self, request):
        room = request.query.get("instance")
        if room not in self.listeners or request.query.get("engine") != "unity":
            raise web.HTTPBadRequest(text="invalid stream")
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                               "Cache-Control": "no-cache"})
        await response.prepare(request)
        queue = asyncio.Queue(maxsize=1)
        self.listeners[room].add(queue)
        if all(self.listeners.values()):
            self.online.set()
        try:
            await response.write(b": ready\n\n")
            while not self.closed.is_set():
                try:
                    data = await asyncio.wait_for(queue.get(), 1)
                except TimeoutError:
                    data = b": keepalive\n\n"
                if data is None:
                    break
                await response.write(data)
        except ConnectionError:
            pass
        finally:
            self.listeners[room].discard(queue)
            if not all(self.listeners.values()):
                self.online.clear()
        return response

    def stop(self):
        self.closed.set()
        for queues in self.listeners.values():
            for queue in queues:
                self.latest(queue, None)

    def actor(self):
        async def empty(request):
            return web.json_response({})

        app = web.Application(client_max_size=16384)
        app.router.add_get("/health", empty)
        app.router.add_post("/presence/subscribe", empty)
        app.router.add_post("/presence", self.publish)
        app.router.add_get("/presence/stream", self.stream)
        return app


@asynccontextmanager
async def loopback(rooms):
    ports = []
    async with AsyncExitStack() as stack:
        for app in (world(A), world(B), rooms.actor()):
            runner = web.AppRunner(app, access_log=None, shutdown_timeout=1.0)
            await runner.setup()
            stack.push_async_callback(runner.cleanup)
            await web.TCPSite(runner, LOOPBACK, 0).start()
            (address,) = runner.addresses
            if address[0] != LOOPBACK:
                raise RuntimeError("unexpected address")
            ports.append(address[1])
        stack.callback(rooms.stop)
        yield ports


def avatar(room, x):
    sign = 1 if room == A else -1
    z = -3 if room == A else .95
    q = [0, 0, 0, 1] if room == A else [0, 1, 0, 0]
    return [[x, 1.6, z, *q],
            [x - sign * .25, 1.35, z + sign * .35, *q],
            [x + sign * .25, 1.35, z + sign * .35, *q]]


async def scripted_peer(rooms, hold=2., linger=1., tick=1/30):
    """One sequence across both rooms. Keep the streams up after the peer stops."""
    await rooms.online.wait()
    clock = asyncio.get_running_loop().time
    start = clock()
    state, seq = "front", 0
    while not rooms.closed.is_set():
        now = clock()
        if state == "front" and now - start >= hold:
            state = "left"
        elif state == "linger" and now - start >= linger:
            return
        if not rooms.local_updates.empty():
            local_room, frame = rooms.local_updates.get_nowait()
            if local_room == B:
                x = frame["head_hands"][0][0]
                if state == "left" and x < -.25:
                    state = "right"
                elif state == "right" and x > .25:
                    state, start = "linger", now
        room = A if state in ("front", "left") else B
        pos = {"front": 0., "left": .32, "right": -.32, "linger": -.32}[state]
        seq += 1
        rooms.deliver(room, dict(sequence=seq, head_hands=avatar(room, pos)))
        await asyncio.sleep(tick)


async def probe(player, output, deadline=60, *, peer_driver=scripted_peer,
                scope="loopback-scripted-peer"):
    """Launch the local desktop test build. The player owns its report format."""
    player = Path(player).resolve(strict=True)
    output = Path(output).resolve()
    output.mkdir(mode=0o700, exist_ok=False)
    report = output / "guest.json"
    rooms = Rooms()
    async with loopback(rooms) as ports:
        driver = asyncio.create_task(peer_driver(rooms))
        try:
            proc = await asyncio.create_subprocess_exec(
                str(player), "-batchmode", "-oasis", *map(str, ports),
                "-oasisPeer", rooms.peer, "1", "-probe", "guest", str(report),
                "-logFile", str(output / "player.log"),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            try:
                async with asyncio.timeout(deadline):
                    code = await proc.wait()
            finally:
                if proc.returncode is None:
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), 3)
                    except TimeoutError:
                        proc.kill()
                        await proc.wait()
        finally:
            completed = driver.done() and not driver.cancelled()
            driver.cancel()
            with suppress(asyncio.CancelledError):
                await driver
            print(json.dumps(dict(scope=scope, posted=rooms.posted,
                                  emitted=rooms.emitted, rejected=rooms.rejected,
                                  peer_stopped=completed, report_created=report.is_file())))
    if code or not completed or not report.is_file() or rooms.rejected:
        raise SystemExit("incomplete probe, inspect local report and player log")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("player", help="path to the test executable")
    parser.add_argument("output", help="new local directory for the report and player log")
    args = parser.parse_args()
    asyncio.run(probe(args.player, args.output))
