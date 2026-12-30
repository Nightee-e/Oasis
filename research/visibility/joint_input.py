"""Anonymous gate lags for the 90 Hz, 20-group-peak experiment. No packet times leave the host."""
import csv
from itertools import groupby
from pathlib import Path
from runpy import run_path
from struct import iter_unpack
import sys

HERE = Path(__file__).resolve().parent
wire = run_path(str(HERE/"wire_pressure.py"))
check, pattern = wire["check"], wire["p"]["pattern"]
K,PERIOD = 1250,9000
FIELDS = ["fast","trial","first","count","lag"]


def lag(nominal,seen):
    # t=0 gate at 1 ms. A receipt exactly on the gate is eligible.
    if not seen:
        return 64
    check(seen>=nominal*10**6//9,"early receipt")
    tick = ((seen-10**6)*9+999999)//10**6
    return min(63,max(0,tick-nominal))


def capture(path,phases):
    raw = path.read_bytes()
    check(len(raw)==90*K*24,"expected 90 generations of 1,250 batches")
    for i,(call,done,seen) in enumerate(iter_unpack("<QQQ",raw)):
        cycle,g = divmod(i,K)
        at = 100*cycle+phases[g]
        check(call>=at*10**6//9 and (not done or done>=call),"call order")
        check(not seen or (done and seen>=call),"receipt order")
        yield lag(at,seen)


def ranges(path,fast,trial,phases):
    i = 0
    for delay,items in groupby(capture(path,phases)):
        n = sum(1 for _ in items)
        yield fast,trial,i,n,delay
        i += n
    check(i==90*K,"truncated")


def gates(source):
    with source.open(encoding="ascii",newline="") as f:
        reader = csv.DictReader(f)
        check(reader.fieldnames==FIELDS,"header")
        result = {}
        for row in reader:
            fast,trial,i,n,delay = (int(row[k]) for k in FIELDS)
            data = result.setdefault((fast,trial),bytearray())
            check(fast in (0,1) and 0<=trial<4,"case")
            check(i==len(data) and n>0 and i+n<=90*K and 0<=delay<=64,"range")
            data.extend(bytes([delay])*n)
    check(result and all(len(v)==90*K for v in result.values()),"length")
    return result


def inputs(source,folder):
    # Text only. Counts on a line make each independent input easy to inspect.
    charges = wire["traces"](wire["ROOT"],"ninety",90,1000000,True)
    low = pattern(90,2)
    new = pattern(90,3)
    check(low[0]==new[0]==596 and low[2]==new[2],"changed phases or fees")
    checks = gates(source)
    folder.mkdir()
    with (folder/"port.txt").open("x",encoding="ascii") as out:
        print(*low[2],file=out)
        for price,slots,_,carry in (low,new):
            check(max(c+n*price for c,n in zip(carry,slots))<13888,"rounding margin")
            print(*slots,file=out)
        for sides in charges:
            for v in sides:
                check(len(v)==146 and all(0<x<=1500 for x in v[1:-1]),"fee")
                print(*v[1:-1],file=out)
    for (fast,trial),data in checks.items():
        (folder/f"lag-{fast}-{trial}.bin").write_bytes(data)


if __name__=="__main__":
    if sys.argv[1:2]==["--capture"]:
        root = Path(sys.argv[2])
        w = csv.writer(sys.stdout,lineterminator="\n")
        w.writerow(FIELDS)
        for b in (0,1):
            for t in range(4):
                w.writerows(ranges(root/str(b)/f"{t}-90-2.bin",b,t,pattern(90,2)[2]))
    elif sys.argv[1:2]==["--one"]:
        w = csv.writer(sys.stdout,lineterminator="\n")
        w.writerow(FIELDS)
        w.writerows(ranges(Path(sys.argv[2]),int(sys.argv[3]),int(sys.argv[4]),pattern(90,2)[2]))
    elif len(sys.argv) in (2,3):
        inputs(Path(sys.argv[2]) if len(sys.argv)==3 else HERE/"joint-lags.csv",Path(sys.argv[1]))
    else:
        raise SystemExit("joint_input.py NEW_FOLDER [INPUT_CSV] | --capture FOLDER | --one FILE FAST TRIAL")
