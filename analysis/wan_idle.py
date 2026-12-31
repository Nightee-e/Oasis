# /// script
# requires-python = ">=3.11"
# dependencies = ["iroh==2.0.0", "pynacl==1.6.2", "psutil==7.2.2; sys_platform == 'win32'"]
# ///
"""Observe one paired iroh session. No application payloads, including pings."""
import asyncio
from collections import Counter
import json
import os
from pathlib import Path
import sys
import time

import iroh
from iroh.iroh_ffi import uniffi_set_default_event_loop

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wan_probe as w
from wan_access import own_sockets

PROTOCOL = b"oasis/paired-idle/1"


class Changes(iroh.PathChangeCallback, iroh.PathEventCallback):
    def __init__(self):
        self.counts = Counter()
        self.changes = []
        self.zero = time.perf_counter_ns()

    def elapsed(self):
        return (time.perf_counter_ns()-self.zero)//1_000_000

    def capture(self, paths):
        kinds = sorted(("ip" if p.is_ip else "relay" if p.is_relay else "other")
                       + ("*" if p.is_selected else "") for p in paths)
        if not self.changes or self.changes[-1][1] != kinds:
            self.changes.append([self.elapsed(), kinds])

    async def on_change(self, paths):
        self.counts["snapshots"] += 1
        self.capture(paths)

    async def on_event(self, event):
        if event.is_lagged():
            self.counts["missed"] += event.missed
        elif event.is_selected():
            self.counts["selected"] += 1
        elif event.is_closed():
            self.counts["closed"] += 1
        elif event.is_opened():
            self.counts["opened"] += 1


async def watch(run, role, conn, ep, seconds, scope):
    before = w.socket_counters(ep)
    record = Changes()
    handles = []
    ticks = []
    try:
        handles.append(conn.watch_path_events(record))
        handles.append(conn.watch_paths(record))
        for second in range(seconds+1):
            await asyncio.sleep(max(0, record.zero/1e9+second-time.perf_counter()))
            paths = conn.paths()
            record.capture(paths)
            selected = [p.rtt_ms for p in paths if p.is_selected]
            ticks.append([record.elapsed(), selected[0] if len(selected) == 1 else None])
            if conn.close_reason() is not None:
                break
        closed = conn.close_reason() is not None
        after = w.socket_counters(ep)
    finally:
        for handle in handles:
            await handle.stop()
    return dict(scope=scope, run=run, role=role, duration_ms=ticks[-1][0],
                closed=closed, payloads=0, changes=record.changes, events=dict(record.counts),
                selected_rtt_ms=ticks, connected=before, end=after)


async def local(run):
    host = await w.endpoint(iroh.SecretKey.generate(), True, alpn=PROTOCOL)
    try:
        client = await w.endpoint(iroh.SecretKey.generate(), True, alpn=PROTOCOL)
        try:
            local_addr, = [a for a in host.bound_sockets() if a.startswith("127.0.0.1:")]
            target = iroh.EndpointAddr(host.id(), None, [local_addr])
            a, b = await asyncio.gather(w.accept_peer(host, client.id(), PROTOCOL),
                                        client.connect(target, PROTOCOL))
            return await asyncio.gather(watch(run, "server", a, host, 4, "loop-idle"),
                                        watch(run, "client", b, client, 4, "loop-idle"))
        finally:
            await client.close()
    finally:
        await host.close()


async def main(run, args):
    w.require(len(run) == 16 and all(c in "0123456789abcdef" for c in run), "run")
    uniffi_set_default_event_loop(asyncio.get_running_loop())
    if args == ["loop"]:
        return await local(run)
    access = args[:1] == ["--access"]
    if access:
        args = args[1:]
        w.require(os.environ.get("NO_PROXY") == "*" and not any(
            k.lower() in ("http_proxy", "https_proxy", "all_proxy", "socks_proxy")
            for k in os.environ), "expected proxy-free test environment")
    alpn = PROTOCOL
    if args[:1] == ["--aps1"]:
        args = args[1:]
        w.RELAY_POLICY = "aps1-1"
        alpn += b"/aps1"
    async with w.paired_endpoint(args, alpn) as ((conn, _, side), ep):
        report = await watch(run, w.ROLES[side], conn, ep, 30, "paired-idle")
        report["relay_policy"] = w.RELAY_POLICY
        if access:
            report["proxy_env"] = "cleared"
            report["tcp_at_end"] = await asyncio.to_thread(own_sockets)
        # Keep the endpoint open briefly for the peer's final sample.
        await asyncio.sleep(2)
        return [report]


if __name__ == "__main__":
    try:
        results = asyncio.run(asyncio.wait_for(main(sys.argv[1], sys.argv[2:]), 315))
        for row in results:
            print(json.dumps(row, separators=(",", ":")), flush=True)
    except Exception as error:
        print("Stopped", type(error).__name__, file=sys.stderr)
        raise SystemExit(1)
