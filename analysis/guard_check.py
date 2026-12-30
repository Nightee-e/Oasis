"""Check terminal arrivals, actual writes and the first-hop clock on both hosts."""
import json
from pathlib import Path
import runpy
from statistics import median

HERE = Path(__file__).resolve().parent
runner = runpy.run_path(str(HERE/"guard_windows.py"))
api = runpy.run_path(str(HERE.parent/"research"/"visibility"/"audit_pipeline.py"))
udp = api["u"]
MS, STEP = udp["MS"], udp["STEP"]


def first_hop(r):
    delays, intervals = [], []
    previous = [None, None]
    trace = r["first_hop_ns"]
    assert len(trace) == udp["WARM"]+udp["COUNT"]
    for g, pair in enumerate(trace, -udp["WARM"]):
        assert len(pair) == 2
        slots = dict(udp["dispatch"]("paced", g, r["swap"]))
        for lane, path in enumerate(pair):
            assert (path is not None) == (lane in slots)
            if path is None:
                continue
            call, read, ack = path
            end = r["arrivals"][g][lane] if g >= 0 else None
            if call is None:
                assert read is ack is end is None
                continue
            assert read is not None and ack is not None
            assert call <= read <= ack and call <= udp["LIMIT"]
            assert end is None or read <= end
            sent = g*STEP+call
            ready = g*STEP+slots[lane]*MS
            if previous[lane]:
                last_g, last_call, last_ack = previous[lane]
                ready = max(ready, last_call+r["busy"]*MS, last_ack)
                if last_g >= 0:
                    intervals.append(sent-last_call)
            assert sent >= ready
            if g >= 0:
                delays.append(sent-ready)
            previous[lane] = (g, sent, g*STEP+ack)
    return delays, intervals


def report(path, paired=False):
    rows = list(map(json.loads, path.read_text(encoding="utf-8").splitlines()))
    order = list(runner["plan"]()) if paired else [(None, c) for c in udp["guard_cases"]()]
    assert len(rows) == len(order)
    for r, (short, case) in zip(rows, order):
        assert (r["swap"], r["busy"], r["stop"], r["mode"], r["slots"],
                "writes" in r, r["reserve"]) == case and r.get("short") == short
        assert r["peak"] == [1, 1]
        if paired:
            assert r["elapsed_ns"] > 0 and r["cpu_ns"] > 0
        api["audit"](r)
        assert udp["metrics"](r)[0] == udp["write_metrics"](r)["writes"]

    for short in ((0, 1) if paired else (None,)):
        for busy in (0, 35):
            group = [r for r in rows if r.get("short") == short and r["busy"] == busy]
            print(path.stem, short, busy)
            if paired:
                cpu = sum(r["cpu_ns"] for r in group)
                duration = sum(r["elapsed_ns"] for r in group)
                print("CPU s, elapsed s, % of one core", cpu/1e9, duration/1e9, round(100*cpu/duration, 3))
            if path.parent == HERE:
                waits, gaps = (sum(items, []) for items in zip(*(first_hop(r) for r in group)))
                print("first missing, median wait ms, median gap ms, >40/all",
                      1200-len(waits), median(waits)/MS, median(gaps)/MS,
                      sum(i > 40*MS for i in gaps), len(gaps))
            for reserve in (0, 3):
                subset = [r for r in group if r["reserve"] == reserve]
                metrics = [udp["write_metrics"](r) for r in subset]
                total = {k: (max if k.startswith("max_") else sum)(m[k] for m in metrics)
                         for k in metrics[0]}
                total["lost_pairs"] = sum(udp["metrics"](r)[3] for r in subset)
                total["expired"] = sum(t.get("expired", 0) for r in subset for t in r["totals"])
                print("reserve", reserve, total)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    report(HERE.parent/"research"/"visibility"/"pipeline-guard-mac.jsonl")
    report(HERE/"guard-windows.jsonl")
    report(HERE/"wait-windows.jsonl", True)
