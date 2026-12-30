"""Audit the 32 fixed-appointment loopback runs, including cold boundaries."""
from collections import defaultdict
from pathlib import Path
import csv
import sys

HEADER = "trial prep lead lanes selected failed missing late in_time min run call_ready ret_ready both before priced priced_min priced_run full plus50".split()
SUMS = "selected failed missing late in_time call_ready ret_ready both before priced full plus50".split()
FIELDS = ["prep","lead","lanes","candidates",*SUMS,"min","run","priced_min","priced_run"]


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(path):
    with path.open(encoding="ascii", newline="") as f:
        source = csv.DictReader(f)
        check(source.fieldnames == HEADER,"header")
        return [{k:int(v) for k,v in row.items()} for row in source]


def summarize(rows):
    grouped = defaultdict(list)
    seen = set()
    for row in rows:
        trial, prep, lead, lanes = (row[k] for k in HEADER[:4])
        key = trial, prep, lead, lanes
        check(key not in seen and 0 <= trial < 4 and prep in (0,1) and
              lead in (0,1) and lanes in (1,2), "trial key")
        seen.add(key)
        check(min(row.values()) >= 0, "negative")
        total = 4 * (104998 if prep else 105955)
        check(row["selected"] == total, "admissions")
        check(total == sum(row[k] for k in ("failed","missing","late","in_time")), "accounting")
        check(row["before"] <= row["in_time"] <= total-row["failed"],"early")
        check(row["both"] <= min(row["in_time"],row["ret_ready"]), "intersection")
        check(row["both"] >= row["in_time"]+row["ret_ready"]-total,"union")
        check(row["both"] <= row["ret_ready"] <= row["call_ready"] <= total-row["failed"],"submission")
        check(max(row["plus50"], row["full"]) <= row["priced"] <= row["both"], "price")
        for value, worst, run in (("in_time","min","run"),("priced","priced_min","priced_run")):
            n, low, longest = row[value],row[worst],row[run]
            check(1250*low <= n <= 1249*360+low, "worst")
            check(longest <= 360-low <= (low+1)*longest, "run")
        check(row["priced_min"] <= row["min"] and row["priced_run"] >= row["run"], "subset")
        grouped[prep, lead, lanes].append(row)
    check(len(seen)==32,"missing runs")
    for condition, group in sorted(grouped.items()):
        yield [*condition, 4*450000, *(sum(r[k] for r in group) for k in SUMS),
               min(r["min"] for r in group), max(r["run"] for r in group),
               min(r["priced_min"] for r in group), max(r["priced_run"] for r in group)]


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).with_name("calendar-udp-mac.csv")
    csv.writer(sys.stdout, lineterminator="\n").writerows([FIELDS, *summarize(read(path))])
