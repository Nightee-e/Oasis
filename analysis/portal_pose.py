# /// script
# requires-python = ">=3.11"
# dependencies = ["iroh==2.0.0", "pynacl==1.6.2", "aiohttp==3.14.5"]
# ///
"""Two authenticated iroh peers for the portal fixture. CLI is loopback only."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import struct
import sys

import iroh

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portal_fixture import A, B, Rooms, avatar, validate
from wan_probe import accept_peer, endpoint, require

ALPN = b"oasis/portal-pose/1"
PACKET = struct.Struct("!BQ21f")
ROOMS = (A, B)


def encode(room, frame):
    seq, pose = validate(room, frame)
    require(seq < 2**64, "sequence range")
    try:
        return PACKET.pack(ROOMS.index(room), seq, *(n for part in pose for n in part))
    except (OverflowError, struct.error) as e:
        raise ValueError("pose range") from e


def decode(data):
    require(len(data) == PACKET.size, "pose length")
    room, seq, *values = PACKET.unpack(data)
    require(room < len(ROOMS), "room")
    frame = dict(sequence=seq, head_hands=[values[i:i+7] for i in (0, 7, 14)])
    validate(ROOMS[room], frame)
    return ROOMS[room], frame


def verify(conn, expected, side, *, alpn=ALPN):
    require(side in (0, 1) and conn.side() == (iroh.Side.CLIENT, iroh.Side.SERVER)[side],
            "connection role")
    require(conn.remote_id().to_bytes() == expected.to_bytes() and conn.alpn() == alpn,
            "wrong peer or protocol")
    require((conn.max_datagram_size() or 0) >= PACKET.size, "datagram size")


@asynccontextmanager
async def local_pair():
    """Yield two (connection, pinned peer id, side) triples, never advertise a peer."""
    server = await endpoint(iroh.SecretKey.generate(), loop=True, alpn=ALPN)
    try:
        client = await endpoint(iroh.SecretKey.generate(), loop=True, alpn=ALPN)
        try:
            addresses = [a for a in server.bound_sockets() if a.startswith("127.0.0.1:")]
            require(len(addresses) == 1, "IPv4 loopback")
            target = iroh.EndpointAddr(server.id(), None, addresses)

            async with asyncio.timeout(8), asyncio.TaskGroup() as group:
                incoming = group.create_task(accept_peer(server, client.id(), ALPN))
                outgoing = group.create_task(client.connect(target, ALPN))
            left = (outgoing.result(), server.id(), 0)
            right = (incoming.result(), client.id(), 1)
            verify(*left)
            verify(*right)
            yield left, right
        finally:
            await client.close()
    finally:
        await server.close()


async def confirm_exit(conn):
    """Called by the host only after its player has left."""
    stream = await conn.open_bi()
    sender = stream.send()
    await sender.write_all(b"left")
    await sender.finish()
    require(await stream.recv().read_to_end(4) == b"gone", "unconfirmed removal")


async def wait_left(conn):
    stream = await conn.accept_bi()
    require(await stream.recv().read_to_end(4) == b"left", "invalid exit")
    return stream.send()


async def confirm_gone(sender):
    await sender.write_all(b"gone")
    await sender.finish()
    require(await sender.stopped() is None, "removal report not delivered")


async def exchange(conn, expected, side, local_updates, deliver, stop, *, alpn=ALPN):
    """Pump one peer until stop.set(). Caller owns the connection and deadline.

    local_updates is a single-slot asyncio.Queue of (room, frame). deliver is
    synchronous. Source identity stays local and comes from the pinned peer.
    """
    verify(conn, expected, side, alpn=alpn)
    require(local_updates.maxsize == 1, "use a single pending local pose")
    stats = dict(sent=0, received=0, send_stale=0, receive_stale=0, invalid=0)

    async def send():
        last = -1
        while not stop.is_set():
            room, frame = await local_updates.get()
            data = encode(room, frame)
            seq = frame["sequence"]
            if seq <= last:
                stats["send_stale"] += 1
                continue
            conn.send_datagram(data)
            last = seq
            stats["sent"] += 1

    async def receive():
        last = -1
        while not stop.is_set():
            data = await conn.read_datagram()
            try:
                room, frame = decode(data)
            except ValueError:
                stats["invalid"] += 1
                continue
            seq = frame["sequence"]
            if seq <= last:
                stats["receive_stale"] += 1
                continue
            last = seq
            deliver(room, frame)
            stats["received"] += 1

    async with asyncio.TaskGroup() as group:
        sender = group.create_task(send())
        receiver = group.create_task(receive())
        await stop.wait()
        sender.cancel()
        receiver.cancel()
    return stats


async def smoke():
    first, second = Rooms(), Rooms("mac")
    stop = asyncio.Event()
    seen = [asyncio.Event(), asyncio.Event()]

    def observer(peer, index, expected_room):
        def receive(room, frame):
            require(room == expected_room and frame["sequence"] == 1, "unexpected pose")
            require(peer.deliver(room, frame), "rejected pose")
            seen[index].set()
        return receive

    async with local_pair() as (left, right):
        async with asyncio.timeout(5), asyncio.TaskGroup() as group:
            tasks = [group.create_task(exchange(*left, first.local_updates,
                                                observer(first, 0, A), stop)),
                     group.create_task(exchange(*right, second.local_updates,
                                                observer(second, 1, B), stop))]
            for peer, room in ((first, B), (second, A)):
                peer.local_updates.put_nowait((room, dict(sequence=1, head_hands=avatar(room, 0))))
            for received in seen:
                await received.wait()
            stop.set()
        return [task.result() for task in tasks]


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("no arguments expected, loopback only")
    print(json.dumps(dict(scope="portal-loopback", packet_bytes=PACKET.size,
                          peers=asyncio.run(smoke()))))
