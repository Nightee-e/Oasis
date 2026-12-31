# /// script
# requires-python = ">=3.11"
# dependencies = ["iroh==2.0.0", "pynacl==1.6.2", "psutil==7.2.2; sys_platform == 'win32'"]
# ///
"""One isolated iroh endpoint. Observe its own relay socket, never publish addresses."""
import asyncio
import ipaddress
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time


def clear_proxy(env):
    for name in list(env):
        if name.lower() in ("http_proxy", "https_proxy", "all_proxy", "socks_proxy",
                            "no_proxy"):
            del env[name]
    env["NO_PROXY"] = env["no_proxy"] = "*"


def category(ip):
    if ip.is_loopback:
        return "loopback"
    if ip in ipaddress.ip_network("198.18.0.0/15"):
        return "benchmark"
    return "global" if ip.is_global else "non-global"


def interface(ip):
    family = "-inet6" if ip.version == 6 else "-inet"
    fields = subprocess.run(["/sbin/route", "-n", "get", family, str(ip)],
                            capture_output=True, text=True, timeout=2).stdout.splitlines()
    for line in fields:
        if line.strip().startswith("interface:"):
            name = line.split()[-1]
            return next((k for k in ("lo", "utun", "en", "ppp", "ipsec") if name.startswith(k)),
                        "other")
    return "unknown"


def own_sockets():
    if sys.platform == "win32":
        import psutil
        # The binding does not expose the native socket needed for SIO_TCP_INFO.
        return [dict(peer=category(ipaddress.ip_address(c.raddr.ip)),
                     https_port=c.raddr.port == 443, route="unknown",
                     recent_ms=None, smoothed_ms=None)
                for c in psutil.Process().net_connections(kind="tcp")
                if c.status == psutil.CONN_ESTABLISHED and c.raddr]
    # On Darwin a duplicated descriptor allows read-only TCP_CONNECTION_INFO.
    # The local SDK's tcp_connection_info has rttcur and srtt (ms) at 40 and 44.
    if sys.platform != "darwin":
        return None
    proc = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", str(os.getpid()),
                           "-iTCP", "-sTCP:ESTABLISHED", "-Ff"], capture_output=True,
                          text=True, timeout=3)
    samples = []
    for field in proc.stdout.splitlines():
        if not field.startswith("f") or not field[1:].isdigit():
            continue
        try:
            with socket.socket(fileno=os.dup(int(field[1:]))) as conn:
                dest, port, *_ = conn.getpeername()
                ip = ipaddress.ip_address(dest)
                raw = conn.getsockopt(socket.IPPROTO_TCP, socket.TCP_CONNECTION_INFO, 256)
                latest, smooth = struct.unpack_from("=II", raw, 40) if len(raw) == 112 else (None, None)
                samples.append(dict(peer=category(ip), https_port=port == 443,
                                    route=interface(ip), recent_ms=latest, smoothed_ms=smooth))
        except (OSError, subprocess.TimeoutExpired, ValueError):
            continue
    return samples


async def main(args):
    if args == ["--no-proxy"]:
        clear_proxy(os.environ)
    elif args:
        raise ValueError("mode")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import wan_probe as w
    w.RELAY_POLICY = "aps1-1"
    row = dict(scope="single-relay", relay_policy=w.RELAY_POLICY,
               mode="no-proxy-env" if args else "inherited", system=sys.platform,
               proxy_var_present=any(key.lower() in ("http_proxy", "https_proxy",
                                      "all_proxy", "socks_proxy") for key in os.environ))
    start = time.perf_counter_ns()
    ep = await w.endpoint(w.iroh.SecretKey.generate())
    try:
        row["online_us"] = (time.perf_counter_ns()-start+999)//1000
        row["tcp"] = []
        for i in range(3):
            if i:
                await asyncio.sleep(1)
            row["tcp"].append(own_sockets())
        row["relay_connected"] = any(s.is_connected for s in ep.home_relay_status())
    finally:
        await ep.close()
    return row


if __name__ == "__main__":
    try:
        print(json.dumps(asyncio.run(main(sys.argv[1:])), separators=(",", ":")))
    except Exception as error:
        print(json.dumps(dict(error=type(error).__name__)))
        raise SystemExit(1)
