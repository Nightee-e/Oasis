"""Compare only within a lane count and trial. The two policies use distinct runs."""
from pathlib import Path
from runpy import run_path
import csv
import sys

base = run_path(str(Path(__file__).with_name("serial_pairs.py")))
check = base["check"]
FIELDS = "trial skip expired skipped".split() + base["FIELDS"][3:]
OUTPUT = ["lanes","skip","candidates","expired","skipped",*base["SUM"],*base["EXTREMES"],
          "wins","ties","losses","delta","min_delta","max_delta"]


def summarize(rows):
    seen = {}
    for r in rows:
        trial, skip, lanes = key = tuple(r[k] for k in ("trial","skip","lanes"))
        check(key not in seen and trial in range(8) and skip in (0,1) and lanes in (1,2), "run key")
        seen[key] = r
        check(r["skipped"]==skip*r["expired"], "skip")
        check(r["expired"]<=r["passed"]-r["in_time"], "expired")
        base["verify"](r,1)
    check(len(seen)==32, "incomplete")
    for lanes in (1,2):
        for skip in (0,1):
            runs = [seen[i,skip,lanes] for i in range(8)]
            diff = [r["in_time"]-seen[i,1-skip,lanes]["in_time"] for i,r in enumerate(runs)]
            sums = ["expired","skipped",*base["SUM"]]
            yield [lanes,skip,8*base["ALL"], *(sum(r[k] for r in runs) for k in sums),
                   *((max if k=="run" else min)(r[k] for r in runs) for k in base["EXTREMES"]),
                   sum(x>0 for x in diff),diff.count(0),sum(x<0 for x in diff),
                   sum(diff),min(diff),max(diff)]


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).with_name("expiry-mac.csv")
    rows = base["read"](path,FIELDS)
    csv.writer(sys.stdout,lineterminator="\n").writerows([OUTPUT,*summarize(rows)])
