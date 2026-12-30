"""Audit the two-hop 50-copy/s crossover without resetting the 50 ms deadline."""
from collections import Counter
import json
from pathlib import Path
import runpy
from statistics import mean

HERE = Path(__file__).resolve().parent
budget = runpy.run_path(str(HERE/"budget_check.py"))
KEYS = ("O1", "O2", "M1", "M2", "T1", "T2")
ORDER = [[KEYS[(j+t) % 6] for j in (0, 1, 5, 2, 4, 3)] for t in range(6)]
MS = 1_000_000


def key(r):
    return r["stage_table"] + ("2" if r["stage_two_pending"] else "1")


def inspect(r):
    assert r["case"] == "FX" and key(r) in (*KEYS, "J1")
    assert type(r["stage_two_pending"]) is bool and not r.get("stage_wait")
    cap = 1 + r["stage_two_pending"]
    c, longest, gates = budget["check"](r)
    checks = r["stage_admission_ns"]
    assert len(checks) == 160 and all(len(pair) == 2 for pair in checks)
    busy = {(g,i):t for g,i,h,t in r["stage_omissions_ns"] if h == 0}
    peaks = []
    for i in (0, 1):
        clock = []
        submitted = active = 0
        for g,pair in enumerate(r["stage_path_ns"]):
            p, mark = pair[i], checks[g][i]
            assert (p is None) == (mark is None)
            if not p:
                continue
            at, occupied = mark
            # 100 slots per lane. Lane roles are exchanged on even trials.
            due = 25*g*MS
            j = 2*submitted + (i ^ r["stage_swap"])
            if r["stage_table"] == "T":
                due = 20*j*MS
            elif r["stage_table"] == "J":
                due += (0, 10, 10, 0, 0)[j % 5]*MS
            submitted += 1
            assert 0 <= occupied <= active and (occupied == cap) == (p[0] is None)
            assert 25*g*MS + at >= due
            if p[0] is None:
                assert at <= busy[g,i]
                continue
            active = occupied + 1
            assert at <= p[0] and p[4] is not None and p[4] >= p[0]
            clock.extend([(25*g*MS+p[0], 1), (25*g*MS+p[4], -1)])
            c["late_relay"] += p[1] is None or p[1] > 50*MS
            c["late_viewer"] += p[2] is not None and (p[3] is None or p[3] > 50*MS)
        assert submitted == 100
        active = peak = 0
        for _, delta in sorted(clock):
            active += delta
            assert 0 <= active <= cap
            peak = max(peak, active)
        assert not active
        peaks.append(peak)
    assert c["timely_paths"] + c["late_viewer"] == c["forwarded"]
    assert c["forwarded"] + c["busy"] + c["expired"] + c["paused"] == 200
    c["charged"] = sum(s[1] for s in r["stage_meter"][8])
    return c, longest, gates, peaks


def report(rows):
    assert all("stage_pause_relay" not in r for r in rows)
    labels = [dict(r, case=key(r)) for r in rows]
    budget["stage"]["feedback"]["check_split"](labels, ORDER, layout="B")
    for name in KEYS:
        counts, gaps, gates, peaks = zip(*(inspect(r) for r in rows if key(r) == name))
        totals = sum(counts, Counter())
        print(name, "on time", [c["timely"] for c in counts],
              "two-route pairs", [c["pairs_with_both_routes"] for c in counts],
              "max missing", gaps, "lane peaks", peaks,
              "gated %", [round(mean(g), 3) for g in zip(*gates)],
              "near fresh %", round(totals["near_us"]/(320_000*len(counts)), 3),
              "totals", dict(totals))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    data = (HERE/"timing-observations.jsonl").read_text(encoding="utf-8").splitlines()
    report(list(map(json.loads, data)))
