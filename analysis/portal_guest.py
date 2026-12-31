# /// script
# requires-python = ">=3.11"
# dependencies = ["iroh==2.0.0", "pynacl==1.6.2", "aiohttp==3.14.5"]
# ///
"""Loopback desktop probe with an iroh hop between the scripted peer and player."""
import argparse
import asyncio
import json
import math
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portal_fixture import Rooms, probe, scripted_peer
from portal_pose import local_pair, exchange
from wan_probe import require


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


def check_report(text):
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("player", help="local test executable")
    parser.add_argument("output", help="new local directory for report and log")
    args = parser.parse_args()
    asyncio.run(run(args.player, args.output))
