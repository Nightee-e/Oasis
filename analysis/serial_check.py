"""Audit both two-hop experiments; one row per cold-start run."""
from collections import Counter
from csv import DictReader
from runpy import run_path
from pathlib import Path
import sys

N = 450000


def read(path):
    with path.open(encoding="ascii",newline="") as f:
        return [{k:int(v) for k,v in r.items()} for r in DictReader(f)]


def verify(rows):
    if not rows:
        raise ValueError("no runs")
    expiry = "skip" in rows[0]
    # Reuse the peer audit for counts, coverage, selection and paired keys.
    audit = run_path(str(Path(__file__).resolve().parents[1]/"research"/"visibility"/
                         ("expiry_pairs.py" if expiry else "serial_pairs.py")))
    list(audit["summarize"](rows))
    keys = ("skip","lanes") if expiry else ("reserve","prep","lanes")
    groups = {}
    for r in sorted(rows,key=lambda x:x["trial"]):
        floor,run = r["floor"],r["run"]
        if floor+min(90,run)>90 or 90-floor>(floor+1)*run:
            raise ValueError("incompatible rolling floor and missing streak")
        groups.setdefault(tuple(r[k] for k in keys),[]).append(r)
    return dict(sorted(groups.items()))


def report(groups):
    print("condition | selected absent late_input missed_gate passed skipped out_failed lost late in_time | %all floor run %groups79 %slack500")
    for case,rows in groups.items():
        c = Counter()
        for row in rows:
            c.update(row)
        n = len(rows)
        print(*case,"|",*(c[k] for k in
            "selected absent late_input missed_gate passed skipped out_failed lost late in_time".split()),
            "|",round(100*c["in_time"]/(N*n),3),min(x["floor"] for x in rows),
            max(x["run"] for x in rows),round(100*c["groups79"]/(1250*n),3),
            round(100*c["slack500"]/(N*n),3))
    if len(groups)==4:
        for lane in (1,2):
            pairs = zip(groups[0,lane],groups[1,lane])
            delta = [b["in_time"]-a["in_time"] for a,b in pairs]
            print("lane",lane,"skip minus send",delta,"wins",sum(x>0 for x in delta))


if __name__=="__main__":
    for arg in sys.argv[1:]:
        print(arg)
        report(verify(read(Path(arg))))
