# /// script
# requires-python = ">=3.11"
# dependencies = ["iroh==2.0.0", "pynacl==1.6.2", "aiohttp==3.14.5"]
# ///
"""Desktop probe with a scripted loopback peer or an explicitly paired host."""
import argparse
import asyncio
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portal_fixture import Rooms, probe, scripted_peer
from portal_pose import ALPN, confirm_gone, local_pair, exchange, wait_left
from wan_probe import paired, require


async def via_iroh(rooms, hold=2., linger=1., tick=1/30):
    outgoing = asyncio.Queue(maxsize=1)
    incoming = asyncio.Queue(maxsize=1)
    stop = asyncio.Event()

    def send(room, frame):
        Rooms.latest(outgoing, (room, frame))

    def receive(room, frame):
        Rooms.latest(incoming, (room, frame))

    actor = SimpleNamespace(local_updates=incoming, deliver=send, online=rooms.online,
                            closed=rooms.closed)
    async with local_pair() as (guest, remote):
        async with asyncio.TaskGroup() as group:
            here = group.create_task(exchange(*guest, rooms.local_updates, rooms.deliver, stop))
            there = group.create_task(exchange(*remote, outgoing, receive, stop))
            try:
                await scripted_peer(actor, hold, linger, tick)
            finally:
                stop.set()
        counts = [here.result(), there.result()]
    for stats in counts:
        require(stats["sent"] and stats["received"] and not stats["invalid"], "empty or invalid hop")
    return counts


def check_report(text, *, walked=False):
    """The Windows guest probe writes five lines of text, despite the suffix."""
    rows = [line.split() for line in text.lstrip("\ufeff").splitlines() if line.strip()]
    require([len(row) for row in rows] == [3, 6, 6, 3, 1], "incomplete guest report")
    first, across, together, empty, done = rows
    require(first[0] == "pixels" and int(first[1]) > 30 and int(first[2]) >= 0,
            "no visible visitor")
    for row, name, expected, same in (
        (across, "across", (.32, -3., .07, 1.), "False"),
        (together, "together", (39.68, .95, 39.93, -1.), "True"),
    ):
        require(row[0] == name and row[-1] == same, "unexpected room")
        if walked and name == "together":
            depth = float(row[2])
            require(0 < depth <= 1.1, "unexpected exit depth")
            expected = (39.68, depth, 39.93, -1.)
        require(all(math.isclose(float(x), y, rel_tol=0, abs_tol=.011)
                    for x, y in zip(row[1:5], expected)), "unexpected visitor pose")
    require(empty == ["pixels", "0", "0"] and done == ["gone"], "visitor remained")
    return dict(visible_pixels=int(first[1]), across=True, together=True, gone=True)


async def run(player, output):
    transfers = []

    async def driver(rooms):
        transfers.extend(await via_iroh(rooms))

    await probe(player, output, peer_driver=driver)
    report = check_report((Path(output) / "guest.json").read_text(encoding="utf-8-sig"))
    print(json.dumps(dict(scope="loopback-iroh-guest", transfers=transfers, **report)))


async def live_guest(wire, player, output):
    stop = asyncio.Event()
    reply = counts = None

    async def driver(rooms):
        nonlocal reply, counts
        async with asyncio.TaskGroup() as group:
            pump = group.create_task(exchange(*wire, rooms.local_updates, rooms.deliver, stop))
            reply = await wait_left(wire[0])
            stop.set()
        counts = pump.result()

    await probe(player, output, peer_driver=driver, scope="paired-guest")
    report = check_report((Path(output) / "guest.json").read_text(encoding="utf-8-sig"), walked=True)
    require(counts["sent"] and counts["received"] and not counts["invalid"],
            "invalid guest exchange")
    await confirm_gone(reply)
    return dict(scope="paired-guest-result", transfers=counts, **report)


async def join(args):
    async with asyncio.timeout(120), paired(["join", *args.join], ALPN) as wire:
        print(json.dumps(await live_guest(wire, args.player, args.output)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("player", help="local test executable")
    parser.add_argument("output", help="new local directory for report and log")
    parser.add_argument("--join", nargs=2, metavar=("KEY_FILE", "SEALED"))
    args = parser.parse_args()
    asyncio.run(join(args) if args.join else run(args.player, args.output))
