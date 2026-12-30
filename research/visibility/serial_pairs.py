"""Account for all 450,000 inputs per four-second two-hop run."""
from collections import defaultdict
from pathlib import Path
import csv
import sys

KEYS = "trial reserve prep lanes".split()
SUM = ("selected source_failed source_missing absent beyond_bound late_input missed_gate "
       "passed out_failed tight lost late in_time slack500").split()
EXTREMES = "gate_floor min run floor groups79".split()
FIELDS = KEYS + SUM[:8] + EXTREMES[:1] + SUM[8:-1] + EXTREMES[1:] + SUM[-1:]
OUTPUT = KEYS[1:] + ["candidates"] + SUM + EXTREMES
K = 1250
ALL = K*360


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(path, fields=FIELDS):
    with path.open(encoding="ascii", newline="") as f:
        rows = csv.DictReader(f)
        check(rows.fieldnames == fields, "header")
        return [{k:int(v) for k,v in row.items()} for row in rows]


def verify(r,prep,spread=False,half=False):
    check(min(r.values()) >= 0, "negative")
    n, passed, timely = r["selected"], r["passed"], r["in_time"]
    expected = (107430,106932) if spread else (105955,104998)
    if half:
        expected = (109496,109194)
    check(n == 4*expected[prep], "selection")
    missing = r["source_failed"] + r["source_missing"]
    check(r["absent"] <= missing <= ALL-n+r["absent"], "input")
    check(r["late_input"] <= r["beyond_bound"] <= n-r["absent"], "release")
    check(n == r["absent"]+r["late_input"]+r["missed_gate"]+passed, "gate")
    check(passed == r.get("skipped",0)+r["out_failed"]+r["lost"]+r["late"]+timely, "delivery")
    check(r["tight"] <= passed-r["out_failed"]-r.get("skipped",0) and r["slack500"] <= timely, "slack")
    low, run, floor, groups = (r[k] for k in EXTREMES[1:])
    check(0 <= floor <= r["gate_floor"] <= (84 if half else 79+int(not prep)), "floor")
    check(K*4*r["gate_floor"] <= passed, "gate minimum")
    quality(timely,low,run,floor,groups)


def quality(timely,low,run,floor,groups):
    check(4*floor <= low <= min(360,270+floor), "windows")
    check(K*low <= timely <= (K-1)*360+low, "minimum")
    check(run <= 360-low <= (low+1)*run, "streak")
    check(groups <= K and (groups == K) == (floor >= 79), "threshold")
    check(groups*4*79+(K-groups)*low <= timely <= ALL-(K-groups)*12, "groups")


def summarize(rows):
    seen = set()
    grouped = defaultdict(list)
    for r in rows:
        trial, reserve, prep, lanes = key = tuple(r[k] for k in KEYS)
        check(key not in seen and trial in range(4) and reserve in (0,1)
              and prep in (0,1) and lanes in (1,2), "run key")
        seen.add(key)
        verify(r,prep)
        grouped[key[1:]].append(r)
    check(len(seen)==32, "incomplete")
    for key, sample in sorted(grouped.items()):
        yield [*key, 4*ALL, *(sum(r[k] for r in sample) for k in SUM),
               *((max if k=="run" else min)(r[k] for r in sample) for k in EXTREMES)]


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).with_name("serial-mac.csv")
    csv.writer(sys.stdout, lineterminator="\n").writerows([OUTPUT,*summarize(read(path))])
