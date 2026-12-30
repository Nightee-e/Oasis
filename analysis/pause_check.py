"""Measure the two-hop forwarding pause against matched, unpaused trials."""
from collections import Counter
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
timing = runpy.run_path(str(HERE/"timing_check.py"))
MS = timing["MS"]
ORDER = [s.split() for s in ("T0 J0 J1 T1", "J0 T1 T0 J1", "T1 J1 J0 T0", "J1 T0 T1 J0")]


def key(r):
    return r["stage_table"] + str(int(r["stage_pause_relay"] is not None))


def measure(r):
    lane = (0, 1, 1, 0)[r["trial"]-1]
    assert r["stage_pause_relay"] in (None, 61+lane)
    assert r["stage_one_pending"] and not r["stage_two_pending"]
    c, _, _, _ = timing["inspect"](r)
    paths = r["stage_path_ns"]
    timely = [{i for i, p in enumerate(pair) if p and p[3] is not None and p[3] <= 50*MS}
              for pair in paths]
    middle = timely[24:40]
    for i, side in ((lane, "selected"), (1-lane, "other")):
        planned = [pair[i] for pair in paths[24:40] if pair[i]]
        assert len(planned) == 10
        c[side+"_busy"] = sum(p[0] is None for p in planned)
        c[side+"_timely"] = sum(i in got for got in middle)
    if r["stage_pause_relay"]:
        assert c["paused"] + c["selected_busy"] == 10 and not c["selected_timely"]
    else:
        assert not c["paused"]
    c["before"] = sum(map(bool, timely[:24]))
    c["middle"] = sum(map(bool, middle))
    c["after"] = sum(map(bool, timely[40:]))
    c["lost_pairs"] = sum(not (a | b) for a,b in zip(middle, middle[1:]))
    c["two_route"] = sum(len(a | b) == 2 for a,b in zip(middle, middle[1:]))
    assert c["before"] + c["middle"] + c["after"] == c["timely"]
    arrivals = [(25*(g-40)*MS + paths[g][lane][3], g)
                for g in range(40,160) if lane in timely[g]]
    # Arrival order, measured from the release of g=40. No imputation if absent.
    first = min(arrivals, default=None)
    return c, None if first is None else (first[1], round(first[0]/MS, 3))


def report(rows):
    labels = [dict(r, case=key(r)) for r in rows]
    timing["budget"]["stage"]["feedback"]["check_split"](labels, ORDER, layout="B")
    for name in ("T0", "T1", "J0", "J1"):
        counts, first = zip(*(measure(r) for r in rows if key(r) == name))
        totals = sum(counts, Counter())
        print(name, "middle", [c["middle"] for c in counts], "first (g, ms)", first,
              "near fresh %", round(totals["near_us"]/1_280_000, 3),
              "totals", dict(totals))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    data = (HERE/"pause-observations.jsonl").read_text(encoding="utf-8").splitlines()
    report(list(map(json.loads, data)))
