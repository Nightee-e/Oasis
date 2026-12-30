"""Hold price, table structure and tick deadlines fixed while minimizing simultaneous samples."""
from pathlib import Path
from runpy import run_path
import csv
import sys

ROOT = Path(__file__).resolve().parent
a = run_path(str(ROOT/"adaptive_slots.py"))
check = a["check"]
CASES = {60:(897,23,5772,6606),90:(596,20,4320,4869)}


def witness(hz):
    size,peak,u,v = CASES[hz]
    high,tails,_ = a["m"]["streams"](hz)
    work = sum((high+high)[u:v])
    for r,d,n in tails[0]:
        if u+(r-u)%len(high)+d<=v:
            work += n*320
    cap = ((v-u)*(1250000//hz)-work)//size
    length = v-u-7*(hz//10)+1
    cycles = (length+99)//100
    missing = cycles*100-length
    demand = cycles*1250-(peak-1)*missing
    check(cap<demand,"lower bound")
    return u,v,work,cap,length,missing,demand


def records():
    with (ROOT/"low-slots.csv").open(encoding="ascii",newline="") as f:
        reader = csv.DictReader(f)
        check(reader.fieldnames==a["FIELDS"],"fields")
        for r in reader:
            yield (*(int(r[key]) for key in a["FIELDS"][:4]),
                   *(list(bytes.fromhex(r[key])) for key in a["FIELDS"][4:]))


if __name__=="__main__":
    if sys.argv[1:]==["--generate"]:
        out = csv.writer(sys.stdout,lineterminator="\n")
        out.writerow(a["FIELDS"])
        for hz,(size,peak,_,_) in CASES.items():
            result = a["generate"](hz,size,1250,peak)
            out.writerow([*result[:4],*(bytes(z).hex() for z in result[4:])])
    else:
        data=list(records())
        check([r[0] for r in data]==[60,90],"missing rate")
        for r in data:
            hz = r[0]
            price,peak,_,_ = CASES[hz]
            check(r[1:3]==(price,1250) and max(r[4])==peak,"wrong plan")
            print(hz,price,peak,witness(hz),a["verify"](*r))
