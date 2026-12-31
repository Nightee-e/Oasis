# /// script
# requires-python = ">=3.10"
# dependencies = ["iroh==2.0.0", "pynacl==1.6.2"]
# ///
"""One approved pair only. Temporary iroh identities. No raw peer metadata in results."""
import asyncio
import base64
from collections import Counter
from contextlib import asynccontextmanager
import ipaddress
import json
import math
import os
from pathlib import Path
import struct
import sys
import time

import iroh
from nacl.public import PrivateKey, PublicKey, SealedBox

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lan_pose import samples, schedule

CLOCK = time.perf_counter_ns
NS = 10**9
ALPN = b"oasis/paired-pose/1"
HEAD = struct.Struct("!cBH")
RELAY_POLICY = "default"
TIMELINE = None
DIRECT_HINT = False
MAX_AGE = 1800
ROLES = ("mac", "win")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def public(key):
    return key.public().to_bytes().hex()


def peer(text):
    require(len(text) == 64 and text == text.lower(), "public id")
    return iroh.EndpointId.from_bytes(bytes.fromhex(text))


def public_socket(value):
    """One canonical numeric socket supplied by the endpoint itself, never a URL."""
    if not isinstance(value, str) or len(value) > 64 or "%" in value:
        return False
    host, _, port = value.rpartition(":")
    if not port.isascii() or not port.isdigit() or not 0 < int(port) <= 65535:
        return False
    try:
        address = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    if not address.is_global or address.is_reserved or address.is_multicast:
        return False
    if address.version == 6 and (address.is_site_local or address.ipv4_mapped):
        return False
    formatted = str(address) if address.version == 4 else f"[{address}]"
    return value == f"{formatted}:{int(port)}"


def endpoint_hint(addr):
    # Never substitute a LAN interface for a missing WAN candidate.
    for candidate in addr.direct_addresses():
        if public_socket(candidate):
            return candidate
    raise ValueError("no global candidate")


def make_key(name):
    """Use a new file in a private temporary directory. Output public ID only."""
    key = iroh.SecretKey.generate()
    inbox = PrivateKey.generate()
    fd = os.open(name, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(b"oasis/wan/1\0"+struct.pack("!Q", int(time.time()))+key.to_bytes()+bytes(inbox))
    print(public(key), bytes(inbox.public_key).hex(), flush=True)


def take_key(name):
    path = Path(name)
    require(not path.is_symlink() and path.is_file(), "key path")
    raw = path.read_bytes()
    prefix = b"oasis/wan/1\0"
    require(raw.startswith(prefix) and len(raw) == len(prefix)+72, "wrong file")
    created = struct.unpack("!Q", raw[len(prefix):-64])[0]
    path.unlink()
    require(0 <= time.time()-created < MAX_AGE, "expired")
    return iroh.SecretKey.from_bytes(raw[-64:-32]), PrivateKey(raw[-32:])


def plan(slow=False):
    if slow:
        return [(name, block*4*NS+j*NS//rate)
                for block, (name, rate) in enumerate((("2a", 2), ("5", 5), ("10", 10), ("2b", 2)))
                for j in range(4*rate)]
    slots = schedule()
    entries = [("warm", i*NS//8) for i in range(8)]
    for j, hz in enumerate((34, 45, 90)):
        base = j*4*NS
        entries.extend((str(hz), (j+1)*NS+t-base) for t in slots if base <= t < base+NS)
    require(len(entries) == 177 and entries[-1][1] < 4*NS, "schedule changed")
    return entries


def selected(conn, ids):
    paths = [p for p in conn.paths() if p.is_selected]
    if len(paths) != 1:
        return "unknown", None
    p = paths[0]
    kind = "relay" if p.is_relay else "ip" if p.is_ip else "unknown"
    # Never serialize a PathSnapshot. Its address and id stay local.
    return kind, [ids.setdefault(p.id, len(ids)), p.rtt_ms, p.stats.lost_packets,
                  p.stats.congestion_events, p.stats.cwnd]


def pressure_plan():
    # Three 6 s, 10 Hz blocks on one connection. Allow 3 s between blocks.
    return [(label, block*9*NS+i*NS//10)
            for block, label in enumerate(("full1", "cap3", "full2")) for i in range(60)]


def skip_stale(label, sent, ack):
    # Count every still-unconfirmed pose, including preceding blocks.
    return label == "cap3" and len(sent)-len(ack) >= 3


def quantile(values, pct):
    if not values:
        return None
    ns = sorted(values)[math.ceil(len(values)*pct/100)-1]
    return (ns+999)//1000


def summary(entries, sent, recv, ack, duplicate, invalid):
    phases = []
    for hz in dict.fromkeys(h for h, _ in entries):
        group = [i for i, (h, _) in enumerate(entries) if h == hz]
        done = [i for i in group if i in ack]
        rtt = [ack[i][0]-sent[i][0] for i in done]
        elapsed = [ack[i][0]-sent[i][1] for i in done]
        phases.append(dict(hz=hz, planned=len(group), sent=sum(i in sent for i in group),
                           received=sum(i in recv for i in group), ack=len(done),
                           send_path=dict(Counter(sent[i][2] for i in group if i in sent)),
                           ack_path=dict(Counter(ack[i][1] for i in done)),
                           rtt_us=[quantile(rtt, p) for p in (50, 95, 100)],
                           launch_p95_us=quantile([sent[i][0]-sent[i][1]
                                                    for i in group if i in sent], 95),
                           slot_ack_8ms=sum(x <= 8_000_000 for x in elapsed),
                           slot_ack_50ms=sum(x <= 50_000_000 for x in elapsed)))
    return dict(phases=phases, duplicates=duplicate, invalid=invalid)


def freshness(entries, receipts):
    # Receipt times and offsets live in different clocks. Only compare intervals.
    newest = -1
    good = []
    for i, at in receipts.items():
        if i > newest:
            good.append((i, at))
            newest = i
    gaps = [b-a for (_, a), (_, b) in zip(good, good[1:])]
    shifts = [at-entries[i][1] for i, at in good]
    return dict(advanced=len(good), obsolete=len(receipts)-len(good),
                tail_missing=len(entries)-1-newest, gap_max_us=quantile(gaps, 100),
                gap_p95_us=quantile(gaps, 95),
                delay_range_us=(max(shifts)-min(shifts)+999)//1000 if shifts else None)


SOCKET_COUNTERS = (
    "holepunch_attempts", "num_conns_opened", "num_conns_direct",
    "paths_direct", "paths_relay", "transport_ip_paths_added", "transport_ip_paths_removed",
    "relay_conns_ratelimited", "relay_conns_failed", "send_relay_queue_full",
    "send_ipv4", "send_ipv6", "send_relay", "recv_data_ipv4", "recv_data_ipv6",
    "recv_data_relay",
)


def socket_counters(ep):
    """A new endpoint per trial. No path, description or peer identifiers."""
    stats = ep.stats()
    return {k: stats["socket:"+k].value if "socket:"+k in stats else None
            for k in SOCKET_COUNTERS}


async def run_pair(conn, expected, side, scope, ep=None):
    require(conn.remote_id().to_bytes() == expected.to_bytes() and conn.alpn() == ALPN,
            "wrong peer or protocol")
    require((conn.max_datagram_size() or 0) >= HEAD.size+412, "MTU")
    snapshot = socket_counters(ep) if ep is not None and TIMELINE is not None else None
    here = samples(ROLES[side])
    there = samples(ROLES[1-side])
    slow = ALPN.endswith(b"/slow")
    pressure = ALPN.endswith(b"/pressure")
    entries = pressure_plan() if pressure else plan(slow)
    skipped = []
    sent, ack, seen = {}, {}, {}
    submitted, replied = {}, {}
    path_ids, at_send, at_ack = {}, {}, {}
    invalid = duplicate = 0

    async def read():
        nonlocal invalid, duplicate
        for _ in range(3*len(entries)):
            data = await conn.read_datagram()
            now = CLOCK()
            if len(data) < HEAD.size:
                invalid += 1
                continue
            kind, which, i = HEAD.unpack_from(data)
            if i >= len(entries):
                invalid += 1
            elif (kind == b"D" and which == 1-side
                  and data[HEAD.size:] == there[i % len(there)]):
                if i in seen:
                    duplicate += 1
                else:
                    seen[i] = now
                    response = HEAD.pack(b"A", which, i)
                    if TIMELINE is not None:
                        start = CLOCK()
                    conn.send_datagram(response)
                    if TIMELINE is not None:
                        replied[i] = (start, CLOCK())
            elif kind == b"A" and which == side and len(data) == HEAD.size and i in sent:
                if i in ack:
                    duplicate += 1
                else:
                    route, at_ack[i] = selected(conn, path_ids)
                    ack[i] = (now, route)
            else:
                invalid += 1

    reader = asyncio.create_task(read())
    base = CLOCK()+25_000_000
    try:
        for i, (label, offset) in enumerate(entries):
            due = base+offset
            if scope == "loop-thread":
                await asyncio.to_thread(time.sleep, max(0, due-CLOCK())/NS)
            else:
                await asyncio.sleep(max(0, due-CLOCK())/NS)
            if pressure and skip_stale(label, sent, ack):
                skipped.append([i, offset, CLOCK()-base])
                continue
            frame = HEAD.pack(b"D", side, i)+here[i % len(here)]
            route, at_send[i] = selected(conn, path_ids)
            sent[i] = (CLOCK(), due, route)
            conn.send_datagram(frame)
            if TIMELINE is not None:
                submitted[i] = CLOCK()
        await asyncio.sleep((12 if slow or pressure else 4)+side)
    finally:
        reader.cancel()
        try:
            await reader
        except asyncio.CancelledError:
            pass
        except iroh.IrohError:
            # The other side may finish draining first. Retain missing ACKs.
            if len(sent)+len(skipped) != len(entries):
                raise
    report = dict(scope=scope, role=ROLES[side], **summary(entries, sent, seen, ack, duplicate, invalid))
    if slow:
        report.update(mode="slow", freshness=freshness(entries, seen))
    if pressure:
        report.update(mode="pressure", skipped=skipped)
    report["relay_policy"] = RELAY_POLICY
    if DIRECT_HINT:
        report["initial_hint"] = "one-public-socket"
    if TIMELINE is not None:
        if snapshot is not None:
            report["socket_counters"] = dict(connected=snapshot, drained=socket_counters(ep))
        # Only relative offsets. Incoming frames and outgoing ACK receipts
        # at the same index belong to opposite directions.
        report["timeline"] = dict(
            run=TIMELINE, version=1,
            paths=[[i, sent[i][2], ack[i][1] if i in ack else None] for i in sent],
            metrics=[[i, at_send[i], at_ack.get(i)] for i in sent],
            sends=[[i, due-base, start-base, submitted[i]-base,
                    ack[i][0]-base if i in ack else None]
                   for i, (start, due, _) in sent.items()],
            reads=[[i, at-base, replied[i][0]-base if i in replied else None,
                    replied[i][1]-base if i in replied else None]
                   for i, at in seen.items()])
    return report


def relay_mode():
    default = iroh.RelayMode.default_mode()
    if RELAY_POLICY == "default":
        return default
    require(RELAY_POLICY == "aps1-1", "relay not in experiment")
    urls = [url for url in default.relay_map().urls() if url.startswith("https://aps1-1.")]
    require(len(urls) == 1, "expected one aps1-1 entry in the default list")
    return iroh.RelayMode.custom_from_urls(urls)


async def endpoint(secret, loop=False, *, alpn=None):
    builder = iroh.EndpointBuilder()
    builder.apply_minimal()
    builder.alpns([ALPN if alpn is None else alpn])
    builder.secret_key(secret.to_bytes())
    if loop:
        builder.bind_addr("127.0.0.1:0")
        # iroh also creates an IPv6 socket unless explicitly bound.
        builder.bind_addr("[::1]:0")
    else:
        builder.relay_mode(relay_mode())
    ep = await builder.bind()
    try:
        if loop:
            sockets = ep.bound_sockets()
            require(bool(sockets) and all(s.startswith(("127.0.0.1:", "[::1]:"))
                                          for s in sockets), "non-loopback bind")
            require(ep.addr().relay_url() is None, "unexpected relay")
        else:
            await asyncio.wait_for(ep.online(), 25)
            require(ep.addr().relay_url() in relay_mode().relay_map().urls(), "home relay")
        return ep
    except BaseException:
        await ep.close()
        raise


async def accept_peer(ep, expected, alpn):
    for _ in range(5):
        incoming = await ep.accept_next()
        if incoming is None:
            break
        try:
            accepted = await asyncio.wait_for(incoming.accept(), 4)
            conn = await asyncio.wait_for(accepted.connect(), 8)
        except (asyncio.TimeoutError, iroh.IrohError):
            continue
        if conn.remote_id().to_bytes() != expected.to_bytes() or conn.alpn() != alpn:
            conn.close(1, b"wrong peer")
            continue
        return conn
    raise RuntimeError("no matching peer")


async def serve(ep, expected, scope):
    conn = await accept_peer(ep, expected, ALPN)
    return await run_pair(conn, expected, 1, scope, ep)


async def join(ep, addr, scope):
    conn = await asyncio.wait_for(ep.connect(addr, ALPN), 25)
    return await run_pair(conn, addr.id(), 0, scope, ep)


async def same_machine(loop, *, threaded=False):
    scope = "loop-thread" if threaded else ("loop" if loop else "bootstrap")
    host = await endpoint(iroh.SecretKey.generate(), loop)
    try:
        client = await endpoint(iroh.SecretKey.generate(), loop)
        try:
            if loop:
                addresses = [x for x in host.bound_sockets() if x.startswith("127.")]
                require(addresses, "need loopback")
                addr = iroh.EndpointAddr(host.id(), None, addresses)
            else:
                require(host.addr().relay_url() is not None, "relay")
                direct = [endpoint_hint(host.addr())] if DIRECT_HINT else []
                addr = iroh.EndpointAddr(host.id(), host.addr().relay_url(), direct)
            reports = await asyncio.gather(serve(host, client.id(), scope), join(client, addr, scope))
            for report, role in zip(reports, ("server", "client")):
                report["role"] = role
            return reports
        finally:
            await client.close()
    finally:
        await host.close()


async def trial(args):
    scope = "paired-iroh"
    if args in (["loop"], ["loop-thread"], ["bootstrap"]):
        return await same_machine(args[0] != "bootstrap", threaded=args[0] == "loop-thread")
    if args == ["online"]:
        ep = await endpoint(iroh.SecretKey.generate())
        try:
            return [dict(relay_policy=RELAY_POLICY, online=True)]
        finally:
            await ep.close()
    async with paired_endpoint(args, ALPN) as (wire, ep):
        return [await run_pair(*wire, scope, ep)]


@asynccontextmanager
async def paired(args, alpn):
    """Keep the endpoint alive for one application with a pinned peer."""
    async with paired_endpoint(args, alpn) as (wire, _):
        yield wire


@asynccontextmanager
async def paired_endpoint(args, alpn):
    relays = sorted(relay_mode().relay_map().urls())
    if len(args) == 3 and args[0] == "host":
        expected = peer(args[1])
        target = PublicKey(bytes.fromhex(args[2]))
        key = iroh.SecretKey.generate()
        ep = await endpoint(key, alpn=alpn)
        try:
            relay = ep.addr().relay_url()
            require(relay in relays, "default relay")
            envelope = [args[1], public(key), relay]
            if DIRECT_HINT:
                envelope.append(endpoint_hint(ep.addr()))
            msg = json.dumps(envelope, separators=(",", ":")).encode()
            sealed = base64.urlsafe_b64encode(SealedBox(target).encrypt(msg)).decode()
            print("OASIS-WAN1", sealed, flush=True)
            conn = await asyncio.wait_for(accept_peer(ep, expected, alpn), 240)
            yield (conn, expected, 1), ep
        finally:
            await ep.close()
    elif len(args) == 3 and args[0] == "join":
        # Only use a reply from the agreed collaborator. A sealed box hides
        # contents but does not establish sender identity on its own.
        key, inbox = take_key(args[1])
        encoded = base64.b64decode(args[2], altchars=b"-_", validate=True)
        envelope = json.loads(SealedBox(inbox).decrypt(encoded))
        require(isinstance(envelope, list) and len(envelope) == 3+int(DIRECT_HINT),
                "different connection modes")
        recipient, name, url, *direct = envelope
        require(not direct or public_socket(direct[0]), "invalid global candidate")
        require(recipient == public(key) and url in relays, "wrong recipient or relay")
        remote = peer(name)
        ep = await endpoint(key, alpn=alpn)
        try:
            addr = iroh.EndpointAddr(remote, url, direct)
            conn = await asyncio.wait_for(ep.connect(addr, alpn), 25)
            require(conn.remote_id().to_bytes() == remote.to_bytes() and conn.alpn() == alpn,
                    "wrong peer or protocol")
            yield (conn, remote, 0), ep
        finally:
            await ep.close()
    else:
        raise ValueError("expected host PEER INBOX or join FILE SEALED")


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["--timeline"]:
            TIMELINE = sys.argv[2]
            require(len(TIMELINE) == 16 and all(c in "0123456789abcdef" for c in TIMELINE),
                    "expected a fresh 16-character lowercase hex run label")
            del sys.argv[1:3]
        if sys.argv[1:2] == ["--direct-hint"]:
            DIRECT_HINT = True
            ALPN += b"/hint"
            sys.argv.pop(1)
            require(sys.argv[-1:] == ["bootstrap"] or "host" in sys.argv[1:4]
                    or "join" in sys.argv[1:4], "hint requires a peer")
        if "--aps1" in sys.argv[1:3]:
            RELAY_POLICY = "aps1-1"
            sys.argv.remove("--aps1")
            ALPN += b"/aps1"
        if sys.argv[1:2] == ["--pressure"]:
            require(TIMELINE is not None, "pressure comparison requires a timeline")
            ALPN += b"/pressure"
            sys.argv.pop(1)
        elif sys.argv[1:2] == ["--slow"]:
            ALPN += b"/slow"
            sys.argv.pop(1)
        if len(sys.argv) == 3 and sys.argv[1] == "prepare":
            make_key(sys.argv[2])
        else:
            for report in asyncio.run(asyncio.wait_for(trial(sys.argv[1:]), 275)):
                print(json.dumps(report, separators=(",", ":")), flush=True)
    except Exception as exc:
        print("Trial stopped", type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
