"""Per-egress necessary byte bounds for the registered 4 s B-layout overlay."""
from fractions import Fraction
from pathlib import Path
import runpy

udp = runpy.run_path(str(Path(__file__).with_name("buffered_udp.py")))
RATE, BUCKET = 28*1024, 4096
COUNT, STEP, DEADLINE, SIZE = 160, 25, 50, 160  # ms, bytes
ROLES = (60, 61, 62, 63)
MODES = {"N": 0, "S": 45, "M": 50, "D": 80}
ORDER = ("NSDM", "SMND", "MDSN", "DNMS")


def schedule(mode, first):
    """Counts per generation by originating sender. Each relay forwards its own copy."""
    if first not in (0, 1):
        raise ValueError("need a lane order")
    rate = MODES[mode]
    sends = {i: [] for i in ROLES}
    for g in range(COUNT):
        if mode in ("N", "D"):
            lanes = () if not rate else (0, 1)
        else:
            lanes = udp["routes"](g, rate, first)
        for i, value in zip(ROLES, (len(lanes), int(0 in lanes), int(1 in lanes), 0)):
            sends[i].append(value)
    return sends


def budget(duration_ms):
    """Largest whole bytes possible even with a full initial bucket."""
    return BUCKET + RATE*duration_ms//1000


def strongest_cut(counts):
    """Minimum constant service rate forced by request bodies in any deadline window.

    Subtract burst once per tested interval. Use exact comparisons, no rounding.
    """
    best = Fraction(0)
    witness = None
    for left in range(len(counts)):
        total = 0
        for right in range(left, len(counts)):
            total += counts[right]*SIZE
            duration = (right-left)*STEP + DEADLINE
            if (total-BUCKET)*1000*best.denominator > best.numerator*duration:
                best = Fraction((total-BUCKET)*1000, duration)
                witness = left, right, total, duration
    return best, witness


def historical():
    """B trials from two different batches. Their egress interval is NOT four seconds."""
    import json
    root = Path(__file__).resolve().parents[2]/"analysis"
    samples = {i: [] for i in ROLES}
    for batch in ("split", "solo"):
        lines = (root/(batch+"-observations.jsonl")).read_text(encoding="utf-8").splitlines()
        for r in map(json.loads, lines):
            if r["case"] == "B":
                for i in ROLES:
                    samples[i].append(r["egress_bytes"][i])
    return {i: (min(v), max(v)) for i, v in samples.items()}


def report():
    body = (4*25*124 + 2*4)*4
    for mode in MODES:
        for node, sends in schedule(mode, 0).items():
            planned = SIZE*sum(sends)
            forced, witness = strongest_cut(sends)
            windows = [sum(sends[i:i+20]) for i in range(0, COUNT, 20)]
            print(mode, node, windows, "body", planned,
                  "4s steady residual", 4*RATE-body-planned,
                  "4s full bucket residual", budget(4000)-body-planned,
                  "4025ms others at most", budget(4025)-planned,
                  "stage B/s lower bound", str(forced), witness)
    print("old counters, different boundaries", historical())


if __name__ == "__main__":
    report()
