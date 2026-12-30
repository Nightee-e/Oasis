"""Compare fixed-budget placements using the registered schedule and actual reads."""
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path
import runpy
from statistics import mean

HERE = Path(__file__).resolve().parent
stage = runpy.run_path(str(HERE/"stage_check.py"))
audit = runpy.run_path(str(HERE.parent/"research"/"visibility"/"stage_audit.py"))
RATES = {"V": (28, 28, 28, 60), "A": (60, 28, 28, 28),
         "L": (28, 44, 44, 28), "B": (36, 36, 36, 36), "F": (37, 38, 37, 32)}
ORDER = [[role+mode for role in seq for mode in ("XD" if t % 2 else "DX")]
         for t, seq in enumerate(("VABL", "ALVB", "LBAV", "BVLA"), 1)]


def fit(off, on):
    """Estimate bytes from equal numbers of trials with and without stage traffic."""
    assert len(off) == len(on)
    jobs = [0]*4
    for r in on:
        for pair in r["stage_path_ns"]:
            for relay, path in enumerate(pair, 1):
                if path:
                    jobs[0] += path[0] is not None
                    jobs[relay] += path[2] is not None
                    jobs[3] += path[3] is not None
    # Rates in KiB/s for the base load and for each additional planned copy/s.
    base, slope = [], []
    for i, share in enumerate((4, 2, 2, 4)):
        a, b = (sum(r["stage_meter"][8][i][1] for r in batch) for batch in (off, on))
        base.append(Fraction(a, len(off)*4096))
        slope.append(Fraction((b-a)*share, jobs[i]*4096))
    return base, slope


def estimate():
    def prior(batch, key):
        lines = (HERE/f"{batch}-observations.jsonl").read_text(encoding="utf-8").splitlines()
        return [r for r in map(json.loads, lines) if r["case"] == key]

    off, on = prior("stage", "N"), prior("admission", "X")
    assert len(off) == len(on) == 4
    base, slope = fit(off, on)
    for speed in (50, 80):
        print(speed, "estimated KiB/s", [round(float(b+speed*s), 4) for b,s in zip(base, slope)])
    bounds = [[(28+k-b)/s for k in range(33)] for b,s in zip(base, slope)]
    plans = [(a,b,c,32-a-b-c) for a in range(33) for b in range(33-a) for c in range(33-a-b)]
    scores = [min(t[k] for t,k in zip(bounds, p)) for p in plans]
    best = max(scores)
    winners = [tuple(28+k for k in p) for p,v in zip(plans, scores) if v == best]
    assert winners == [RATES["F"]]
    print(len(plans), "estimates, best copies/s", float(best), "rates", winners)
    print("even copies/s", float(min(t[8] for t in bounds)))
    # Sensitivity only. Take the worst of all sixteen combinations for each role.
    models = [fit([n], [x]) for n in off for x in on]
    worst = [[min((28+k-b[i])/s[i] for b,s in models) for k in range(33)] for i in range(4)]
    low = [min(t[k] for t,k in zip(worst, p)) for p in plans]
    optimum = max(low)
    print("worst combination, best copies/s", float(optimum), "rates",
          [tuple(28+k for k in p) for p,v in zip(plans, low) if v == optimum])
    for role in ("B", "F"):
        print(role, "worst copies/s", float(min(t[u-28] for t,u in zip(worst, RATES[role]))))


def check(r):
    role, mode = r["case"]
    rates = r["stage_Bps"]
    assert rates == [1024*k for k in RATES[role]]
    assert 96*r["Bps"] + sum(rates) == 2832*1024
    assert mode in ("X", "D")
    if mode == "D":
        assert not (r["stage_expire"] or r["stage_one_pending"] or r["stage_omissions_ns"])
    c, longest = stage["inspect"]({**r, "case": mode})
    assert c["planned"] == c["first_calls"] + c["busy"] == (200 if mode == "X" else 320)
    c["relay_generations"] = sum(any(p and audit["timely"](p[1]) for p in pair)
                                 for pair in r["stage_path_ns"])
    assert c["timely"] <= c["relay_generations"] <= 160 - c["unsent"]
    lanes = [{i for i,p in enumerate(pair) if p and audit["timely"](p[3])}
             for pair in r["stage_path_ns"]]
    c["pairs_with_both_routes"] = sum(len(a | b) == 2 for a,b in zip(lanes, lanes[1:]))
    assert c["pairs_with_both_routes"] + c["missed_pairs"] <= 159
    joint = audit["members"](r)["joint"]
    assert len(joint & audit["NEAR"]) == c["near_joint"]
    c["joint"] = len(joint)
    c["near_us"] = sum(r["stage_fresh_us"][i][0] for i in audit["NEAR"])
    meters = audit["meter"](r, rates)
    return c, longest, [100*wait/span for _, wait, span in meters]


def report(batch, order):
    print(batch)
    lines = (HERE/f"{batch}-observations.jsonl").read_text(encoding="utf-8").splitlines()
    rows = list(map(json.loads, lines))
    stage["feedback"]["check_split"](rows, order, layout="B")
    for key in order[0]:
        runs = [check(r) for r in rows if r["case"] == key]
        counts, longest, gates = zip(*runs)
        totals = sum(counts, Counter())
        print(key, "on time", [c["timely"] for c in counts], "longest missing", longest,
              "near fresh %", round(totals["near_us"]/1_280_000, 4),
              "gated %", [round(mean(g), 3) for g in zip(*gates)], "totals", dict(totals))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    estimate()
    report("budget", ORDER)
    report("fitted", [[role+"X" for role in seq] for seq in ("BF", "FB", "FB", "BF")])
