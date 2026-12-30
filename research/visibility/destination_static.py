"""Install a previous feasible schedule once. No per-gate control traffic."""
from pathlib import Path
from runpy import run_path
from struct import iter_unpack
import csv
import sys

d=run_path(str(Path(__file__).with_name("destination_check.py")))
check=d["check"]
_,slots,phase,_=d["J"]["pattern"](90,3)
FIELDS=("direction source target rotation planned done miss worst run empty stale peak gap").split()


def ledger(path):
    # Only applies to the fixed T64 reservations and even tail schedule.
    a,b=4338,4869
    raw=path.read_bytes()
    public=d["J"]["HERE"]/"window_floor.py"
    high=run_path(str(public))["upper"]()[0]
    window=list(iter_unpack("<4H",raw[8*sum(slots[:a]):8*sum(slots[:b])]))
    free=[(b-a)*13888-high-596*sum(g!=65535 for g in row) for row in zip(*window)]
    active=sum(n>0 for n in slots[a+1:b])
    # Full fixed-size reports, length up to grant + 19, then at most grant
    # pairs of (age:6 bits, group:11 bits) per queue, four queues per source.
    request=sum((4*(6+17*n)+7)//8 for n in slots[a+1:b] if n)
    return free,active,request


def reuse(ages,lags,shift):
    # Slot time and group ID are both immutable. Do not substitute a different
    # group, retry an expired update or send a stale packet from an earlier cycle.
    return [bytearray(a if a and lag+10<=a else 0
                      for a,lag in zip(row,lags[(s+shift)%4]))
            for s,row in enumerate(ages)]


def report(root):
    lag={label:[(root/folder/f"lag-1-{s}.bin").read_bytes() for s in range(4)]
         for label,folder in [("original","input"),("early","early")]}
    w=csv.writer(sys.stdout,lineterminator="\n")
    w.writerow(FIELDS)
    for direction,sign in [("plus",1),("minus",-1)]:
        path=root/"case-early"/f"{direction}-capped.bin"
        free,active,request=ledger(path)
        check((free,active,request)==([380,380,380,2168],282,49073),"control window")
        # Each schedule is tested at its own gate and also after reassigning
        # whole source traces. Only the original schedule is tested at both cuts.
        for source,target in [("original","original"),("original","early"),("early","early")]:
            path=root/f"case-{source}"/f"{direction}-capped.bin"
            ages=d["read_trace"](path,phase,slots,lag[source],0,sign)
            planned=sum(len(row)-row.count(0) for row in ages)
            for shift in range(4):
                result=d["summary"](reuse(ages,lag[target],shift))
                check(result[0]<=planned,"unplanned send")
                if not shift and source==target:
                    check(result[0]==planned,"self-replay")
                w.writerow([direction,source,target,shift,planned,*result])


if __name__=="__main__":
    report(Path(sys.argv[1]))
