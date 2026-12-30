"""Common headroom for every arrival interval on the periodic 60/90 Hz calendars."""
from itertools import accumulate
from pathlib import Path
from runpy import run_path
import csv
import sys

HERE = Path(__file__).resolve().parent
MAC = HERE.parent/"research"/"visibility"
low = run_path(str(MAC/"low_peak.py"))
adaptive = low["a"]
check = adaptive["check"]


def upper(hz):
    _,peak,_,_ = low["CASES"][hz]
    _,_,_,capacity,length,gap,_ = low["witness"](hz)
    return ((length+gap)//100)*1250-gap*peak,capacity


def verify(row):
    hz,size,k,first,samples,slots = row
    cost,peak,_,_ = low["CASES"][hz]
    check((size,k,first,max(samples))==(cost,1250,0,peak),"condition")
    adaptive["verify"](*row)
    x = list(accumulate(slots*2,initial=first))
    y = list(accumulate(samples*hz,initial=0))
    delta = 7*(hz//10)-1
    check(all(x[i]<=y[i] for i in range(len(slots))),"service before release")
    floor = min(x[i+delta]-v for i,v in enumerate(y))
    demand,capacity = upper(hz)
    check(floor==4==capacity-demand,"uniform margin")
    return floor


def records():
    with (HERE/"margin-slots.csv").open(encoding="ascii",newline="") as f:
        data = list(csv.DictReader(f))
    check([int(r["hz"]) for r in data]==[60,90],"rates")
    for r in data:
        yield (*(int(r[k]) for k in adaptive["FIELDS"][:4]),
               *(list(bytes.fromhex(r[k])) for k in adaptive["FIELDS"][4:]))


if __name__=="__main__":
    if sys.argv[1:]==["--generate"]:
        out = csv.writer(sys.stdout,lineterminator="\n")
        out.writerow(adaptive["FIELDS"])
        for hz,(cost,peak,_,_) in low["CASES"].items():
            r = adaptive["generate"](hz,cost,1250,peak,margin=4)
            verify(r)
            out.writerow([*r[:4],*(bytes(x).hex() for x in r[4:])])
    else:
        for r in records():
            print(r[0],upper(r[0]),verify(r),adaptive["verify"](*r))
