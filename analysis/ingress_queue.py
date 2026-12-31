"""Reconstruct the measured longest Windows interruption from the exported plan."""
from bisect import bisect_right
import csv
from pathlib import Path
import sys

import ingress_bound as b
import progress_pairs as p


def verify(root,plan):
    rows = p.read(Path(__file__).with_name("ingress-access-windows.csv"))
    p.audit(rows)
    p.verify_layout(rows,root)
    row = max(rows,key=lambda r:r["gap_ns"])
    g,first,size = (row["miss_"+k] for k in ("group","first","len"))
    p.check(row["mode"]==row["prep"]==row["partial"]==1 and
            (g,first-1,first+size)==(row["gap_group"],row["gap_before"],row["gap_after"]),
            "unmatched interval")
    p.check(size==row["miss_unselected"]+row["miss_packed_late"],"unknown late IDs")
    jobs,required = b.tasks(root,"early")
    phase = (root/"phases.bin").read_bytes()
    slots = (root/"slots.bin").read_bytes()
    _,pos = p.calendar.load(root,"early-rotated",phase,slots,(root/"early-rotated-bounds.bin").read_bytes())
    carry = list(map(int,(root/"carry.txt").read_text().split()))
    selected = {}
    for c in range(first,first+size):
        release,_,_ = jobs[c%90*1250+g]
        optional = ((c%90*100+phase[g],g) in pos and (c+g)%2==0 and
                    (500000+(499999+g)%500000)%3!=0)
        if (release,g) in required or optional:
            tick,k = pos[c%90*100+phase[g],g]
            selected[c] = ((tick+100)*13888+carry[tick%9000]+596*k)*1_000_000//124992+c//90*b.PERIOD
    p.check(len(selected)==row["miss_packed_late"],"wrong grant")
    starts = [[],[]]
    seen = bytearray(450000)
    targets = []
    with plan.open(newline="",encoding="ascii") as stream:
        reader = csv.reader(stream)
        p.check(next(reader)=="lane cycle group sample_ns start_ns target_ns".split(),"columns")
        for data in reader:
            lane,c,group,r,t,d = map(int,data)
            p.check(lane in (0,1) and 0<=group<1250 and 0<=c<360,"ID")
            key = c*1250+group
            p.check(not seen[key],"duplicate")
            seen[key] = 1
            release,due,_ = jobs[key%112500]
            offset = c//90*b.PERIOD
            p.check((r,d)==(release+offset,due+offset) and r<=t<=d-2*b.H-3301187,"timing")
            seq = starts[lane]
            p.check(not seq or t>=seq[-1]+b.H,"lane order")
            if group==g and c in selected:
                targets.append((lane,len(seq),d,c))
            seq.append(t)
    p.check(all(seen) and all(len(seq)==225000 for seq in starts),"missing jobs")
    bounds = [(b.waiting(starts[lane],i,d,row["pack_gap_ns"]),c,lane)
              for lane,i,d,c in targets]
    print("group",g,"measured late",len(bounds),"min/max (pending, generation, lane)",
          min(bounds),max(bounds))
    # Independent cross-check at the actual cut. Exclude job i itself.
    proof = Path(__file__).resolve().parents[1]/"research/visibility/ingress-175.csv"
    with proof.open(encoding="ascii",newline="") as stream:
        expected = {int(x["cycle"]):list(map(int,x.values())) for x in csv.DictReader(stream)}
    waits = {}
    for lane,i,_,c in targets:
        times,cut = starts[lane],selected[c]
        end = bisect_right(times,cut)
        values = [cut+1-times[j] for j in range(i+1,end)]
        for j,delay in enumerate(values,i+1):
            p.check((lane,j) not in waits,"overlapping witnesses")
            waits[lane,j] = delay
        actual = [c,lane,i,times[i],cut,len(values),sum(x>=10**6 for x in values),sum(values)]
        p.check(actual==expected.pop(c),"actual-cut evidence")
    p.check(not expected,"unused evidence")
    print("distinct successors",len(waits),"at least 1 ms",sum(x>=10**6 for x in waits.values()))


if __name__=="__main__":
    verify(*map(Path,sys.argv[1:]))
