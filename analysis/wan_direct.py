# /// script
# requires-python = ">=3.11"
# dependencies = ["iroh==2.0.0", "pynacl==1.6.2"]
# ///
"""One pinned peer and one sealed endpoint candidate. No relay on the data path."""
import asyncio
import base64
import json
from pathlib import Path
import sys
import time

import iroh
from nacl.public import PublicKey, SealedBox

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wan_probe as w

PROTOCOL = b"oasis/paired-pose/direct-only/slow"
VERSION = "direct-1"


def clear(ep):
    return not ep.home_relay_status() and ep.addr().relay_url() is None


async def direct_endpoint(secret, local=False):
    builder = iroh.EndpointBuilder()
    builder.apply_minimal()
    builder.relay_mode(iroh.RelayMode.disabled())
    builder.secret_key(secret.to_bytes())
    builder.alpns([PROTOCOL])
    if local:
        builder.bind_addr("127.0.0.1:0")
        builder.bind_addr("[::1]:0")
    ep = await builder.bind()
    try:
        w.require(clear(ep), "unexpected relay")
        if local:
            w.require(all(addr.startswith(("127.0.0.1:", "[::1]:"))
                          for addr in ep.bound_sockets()), "local binds")
        return ep
    except BaseException:
        await ep.close()
        raise


async def withdraw(ep):
    """Keep the UDP bindings while removing the relays used for address discovery."""
    candidate = w.endpoint_hint(ep.addr())
    initial = sorted(ep.bound_sockets())
    for url in iroh.RelayMode.default_mode().relay_map().urls():
        w.require(await ep.remove_relay(url), "relay removal")
    async with asyncio.timeout(5):
        while not clear(ep):
            await asyncio.sleep(.05)
    w.require(initial and initial == sorted(ep.bound_sockets()), "socket change")
    return candidate


def checked(ep, conn, expected):
    w.require(clear(ep) and conn.remote_id().to_bytes() == expected.to_bytes()
              and conn.alpn() == PROTOCOL, "peer or relay mismatch")
    paths = conn.paths()
    w.require(paths and all(p.is_ip and not p.is_relay for p in paths)
              and sum(p.is_selected for p in paths) == 1, "not IP")


def seal(run, recipient, key, inbox, address):
    w.require(w.public_socket(address), "candidate")
    body = [VERSION, run, recipient, w.public(key), address]
    data = json.dumps(body, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(SealedBox(inbox).encrypt(data)).decode()


def unpack(run, key, inbox, token):
    raw = base64.b64decode(token, altchars=b"-_", validate=True)
    version, trial, recipient, name, address = json.loads(SealedBox(inbox).decrypt(raw))
    w.require((version, trial, recipient) == (VERSION, run, w.public(key))
              and w.public_socket(address), "candidate or identity")
    return w.peer(name), address


async def send(ep, conn, expected, side, status):
    checked(ep, conn, expected)
    status["stage"] = "poses"
    report = await w.run_pair(conn, expected, side, status["scope"])
    checked(ep, conn, expected)
    for phase in report["phases"]:
        for counter in ("send_path", "ack_path"):
            w.require(set(phase[counter]) <= {"ip"}, "unexpected route")
    report.update(relay_policy="disabled", stage="complete", connected=True)
    if "dial_us" in status:
        report["dial_us"] = status["dial_us"]
    return report


async def host(run, identity, box, status):
    status["stage"] = "discovery"
    expected = w.peer(identity)
    inbox = PublicKey(bytes.fromhex(box))
    key = iroh.SecretKey.generate()
    ep = await w.endpoint(key, alpn=PROTOCOL)
    try:
        status["stage"] = "withdraw"
        candidate = await withdraw(ep)
        token = seal(run, identity, key, inbox, candidate)
        print("OASIS-DIRECT1", token, flush=True)
        status["stage"] = "accept"
        conn = await asyncio.wait_for(w.accept_peer(ep, expected, PROTOCOL), 120)
        return await send(ep, conn, expected, 1, status)
    finally:
        await ep.close()


async def join(run, path, token, status):
    status["stage"] = "envelope"
    key, inbox = w.take_key(path)
    expected, address = unpack(run, key, inbox, token)
    ep = await direct_endpoint(key)
    try:
        status["stage"] = "dial"
        target = iroh.EndpointAddr(expected, None, [address])
        start = time.perf_counter_ns()
        try:
            conn = await asyncio.wait_for(ep.connect(target, PROTOCOL), 15)
        finally:
            status["dial_us"] = (time.perf_counter_ns()-start+999)//1000
        return await send(ep, conn, expected, 0, status)
    finally:
        await ep.close()


async def local():
    left = await direct_endpoint(iroh.SecretKey.generate(), local=True)
    try:
        right = await direct_endpoint(iroh.SecretKey.generate(), local=True)
        try:
            addresses = [a for a in right.bound_sockets() if a.startswith("127.0.0.1:")]
            w.require(len(addresses) == 1, "missing loopback")
            target = iroh.EndpointAddr(right.id(), None, addresses)
            async with asyncio.timeout(5), asyncio.TaskGroup() as group:
                accepted = group.create_task(w.accept_peer(right, left.id(), PROTOCOL))
                dialed = group.create_task(left.connect(target, PROTOCOL))
            return await asyncio.gather(
                send(left, dialed.result(), right.id(), 0, {"scope": "loop-direct"}),
                send(right, accepted.result(), left.id(), 1, {"scope": "loop-direct"}))
        finally:
            await right.close()
    finally:
        await left.close()


async def trial(run, args, status):
    w.require(len(run) == 16 and all(x in "0123456789abcdef" for x in run), "run")
    w.ALPN = PROTOCOL
    w.TIMELINE = run
    if args == ["loop"]:
        return await local()
    w.require(len(args) == 3 and args[0] in ("host", "join"), "expected host or join")
    status.update(scope="paired-iroh", run=run, role="win" if args[0]=="host" else "mac")
    op = host if args[0] == "host" else join
    return [await op(run, args[1], args[2], status)]


if __name__ == "__main__":
    state = dict(stage="setup", scope="local")
    try:
        reports = asyncio.run(asyncio.wait_for(trial(sys.argv[1], sys.argv[2:], state), 210))
        for report in reports:
            print(json.dumps(report, separators=(",", ":")))
    except Exception as error:
        state.update(completed=False, error=type(error).__name__)
        print(json.dumps(state, separators=(",", ":")), flush=True)
        raise SystemExit(1)
