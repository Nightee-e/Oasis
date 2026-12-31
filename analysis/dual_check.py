"""Audit the D64 port calendar independently of the Rust placement rules."""
from collections import Counter
from pathlib import Path
from runpy import run_path
import csv
import sys

mac = run_path(str(Path(__file__).resolve().parents[1]/"research/visibility/sample_cuts.py"))
MS = 1_000_000


def check(ok,reason):
    if not ok:
        raise ValueError(reason)


def verify(rows,uniform=None):
    # Expand the existing public matching demands over a full second.
    expected = Counter()
    for a,b,count,size in mac["dual_batches"](64,1):
        check(b-a==57 and a%75 in (3,45),"public release or deadline")
        kind = "stage" if size==160 else "feedback" if a%75==45 else "reply"
        for lap in (0,20):
            expected[lap+a//75,kind] += count
    seen = Counter()
    masks = [0]*1250
    end = MS
    margin = 20*MS
    for r in rows:
        j,i,n,c,start = (int(r[k]) for k in ("period","id","count","cycle","start_ns"))
        kind = r["kind"]
        check(0<=j<40 and n>0 and start>=end,"overlap or period")
        if kind=="pose":
            check(n==1 and 0<=i<1250 and 0<=c<90,"pose ID")
            check(not masks[i]>>c & 1,"duplicate generation")
            masks[i] |= 1<<c
            tick = c*100+16+25*(i%4)
            end = start+596*8
            check(tick//225==j and (tick+9)*MS<=9*start and
                  9*end<=(tick+72)*MS,"pose timing")
        else:
            check((j,kind) in expected and c==0 and i==seen[j,kind],"public ID")
            seen[j,kind] += n
            release = (25*j+(15 if kind=="feedback" else 1))*MS
            end = start+n*(160 if kind=="stage" else 64)*8
            check(release<=start and end<=release+19*MS,"public timing")
            margin = min(margin,release+19*MS-end)
    check(end<=1001*MS and seen==expected,"cross-second boundary or public counts")
    check(all(mask.bit_count()==(uniform if uniform is not None else 79 if g<306 else 34)
              for g,mask in enumerate(masks)),
          "delivery count")
    return masks,margin


def switches(masks):
    # Any promotion or demotion crosses at most one table seam in 90 samples.
    count = 0
    for g in range(306):
        for h in range(306,1250):
            if g%4==h%4:
                check(masks[h]&~masks[g]==0,"new tier loses a protected sample")
                count += 1
    return count


def seam(rows,masks):
    ends = [[] for _ in masks]
    for r in rows:
        if r["kind"]=="pose":
            ends[int(r["id"])].append(int(r["start_ns"])+596*8)
    # Within each phase a center owns four neighboring slots in a
    # five-group block and two in a three-group block.
    gaps = []
    for phase in range(4):
        centers = list(range(phase,306,4))
        others = [g for g in range(306,1250) if g%4==phase]
        large = len(others)//2-len(centers)
        for i,g in enumerate(centers):
            for _ in range(4 if i<large else 2):
                h = others.pop(0)
                for a,b in ((g,h),(h,g)):
                    gaps.append((1000*MS+ends[b][0]-ends[a][-1],a,b))
        check(not others,"unassigned low slot")
    return max(gaps)


if __name__=="__main__":
    with open(sys.argv[1],encoding="ascii") as stream:
        rows = list(csv.DictReader(stream))
    masks,margin = verify(rows)
    print("poses",sum(m.bit_count() for m in masks),"public slack ns",margin,
          "phase-compatible swaps",switches(masks))
    print("largest four-cycle seam (ns, from, to)",seam(rows,masks))
