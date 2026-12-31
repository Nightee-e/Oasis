"""Summarize epoch_udp local outputs, including missed or late mandatory samples."""
import csv
from pathlib import Path
import re
import sys


def floor(cycles):
    mask = sum(1<<c for c in cycles)
    return min(((mask>>i)&((1<<90)-1)).bit_count() for i in range(451))


def summarize(path):
    _,trial,table,timeout = path.stem.split("-")
    common = {"published":34,"reserve":35}[table]
    log = path.with_suffix(".check").read_text("ascii").splitlines()
    raw,idle,decoded = map(int,re.fullmatch(r"raw (\d+) timeouts (\d+) decoded (\d+)",log[-1]).groups())
    unsafe = [int(line.split()[-1]) for line in log[:-1]]
    assert unsafe[1]==unsafe[2]>0 and len(unsafe)==6
    with path.open(encoding="ascii") as f:
        reader = csv.reader(f)
        next(reader)
        rows = [tuple(map(int,row)) for row in reader]
    assert len(rows)==(531 if common==34 else 540)
    assert decoded==sum(d>0 for *_,d in rows)<=raw<=len(rows)
    assert all(b[4]-a[4]>=4768 for a,b in zip(rows,rows[1:]))
    for lane in range(2):
        seq = [r for r in rows if r[0]==lane]
        assert len({r[1] for r in seq})==len(seq)
        assert all(0<=c<540 and slot<=called and (not end or end>=called)
                   for _,c,_,_,slot,called,end in seq)
        fixed = [c for _,c,b,*_ in seq if b]
        assert floor(fixed)==common and len(fixed)==common*6
        missing = sum(d==0 for *_,d in seq)
        timely = [(c,b,d) for _,c,b,s,_,_,d in seq if d and 9*d<=s+72000000]
        times = sorted(d for c,b,d in timely)
        yield (trial,common,timeout,raw,idle,raw-decoded,lane,len(seq),missing,
               len(seq)-missing-len(timely),floor(c for c,b,d in timely if b),
               floor(c for c,b,d in timely),max(y-x for x,y in zip(times,times[1:])))


if __name__=="__main__":
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow("round,base,timeout_ms,raw,timeouts,rejected,lane,planned,missing,late,base_floor,all_floor,max_gap_ns".split(","))
    for name in sys.argv[1:]:
        out.writerows(summarize(Path(name)))
