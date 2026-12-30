"""Paired Windows replay of the Mac loopback schedule, changing only idle waiting."""
from contextlib import ExitStack
import json
from pathlib import Path
import runpy
from selectors import DefaultSelector
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
udp = runpy.run_path(str(ROOT/"research"/"visibility"/"pipeline_udp.py"))


class ShortSleep(DefaultSelector):
    def select(self, timeout):
        events = super().select(0)
        if events or timeout <= 0:
            return events
        time.sleep(min(timeout, 0.001))
        return super().select(0)


def plan():
    for case in udp["guard_cases"]():
        swap, busy, stop, _, _, _, reserve = case
        first = (swap + bool(busy) + stop + 1 + bool(reserve)) % 2
        for short in (first, 1-first):
            yield short, case


def run(short, case):
    # Match pipeline_udp.run, including its socket creation order.
    with ExitStack() as stack:
        sel = stack.enter_context((ShortSleep if short else DefaultSelector)())
        socks, addr = {}, {}
        for v in udp["NODES"]:
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            sock.bind((udp["LOOP"], 0))
            sock.setblocking(False)
            sel.register(sock, udp["EVENT_READ"], v)
            socks[v], addr[v] = sock, sock.getsockname()
        start = time.perf_counter_ns()
        cpu = time.process_time_ns()
        r = udp["measure"](sel, socks, addr, *case)
        r["cpu_ns"] = time.process_time_ns()-cpu
        r["elapsed_ns"] = time.perf_counter_ns()-start
        r["short"] = short
        return r


def compact(raw):
    row = udp["summarize"](raw)
    for k in ("short", "elapsed_ns", "cpu_ns"):
        if k in raw:
            row[k] = raw[k]
    row["first_hop_ns"] = [[p[0] if p else None for p in pair] for pair in raw["hops"]]
    return row


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "compact":
        with Path(sys.argv[2]).open(encoding="utf-8") as src, Path(sys.argv[3]).open("x", encoding="utf-8") as dest:
            for line in src:
                print(json.dumps(compact(json.loads(line)), separators=(",", ":")), file=dest)
        sys.exit(0)
    if len(sys.argv) != 2:
        sys.exit("guard_windows.py RAW | guard_windows.py compact RAW SUMMARY")
    with Path(sys.argv[1]).open("x", encoding="utf-8") as dest:
        for i, (short, case) in enumerate(plan(), 1):
            raw = run(short, case)
            print(json.dumps(raw, separators=(",", ":")), file=dest, flush=True)
            r = udp["summarize"](raw)
            w = udp["write_metrics"](r)
            print(i, short, case[1], case[-1], w["writes"], w["over250"],
                  w["over4frames"], round(raw["cpu_ns"]/1e6), flush=True)
