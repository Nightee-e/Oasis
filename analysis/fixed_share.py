"""Split a fixed-base D64 table into immutable and optional full matchings."""
from collections import Counter,defaultdict
import csv
import sys

import dual_check as d


def fill_busy(samples,busy):
    # Each busy period supplies exactly one possible sample number per phase.
    period = [{} for _ in range(4)]
    cycles = {(j,p):(225*j+16+25*((p-j)%4))//100 for j,p in busy}
    space = {k:len(slots) for k,slots in busy.items()}
    for (j,p),c in cycles.items():
        period[p][c] = j
    owners = defaultdict(list)
    for g,seq in enumerate(samples):
        p = g%4
        for a,z in zip(seq,seq[1:]+[seq[0]+90]):
            if z-a<=5:
                continue
            choices = [c for c in range(a+1,z) if c%90 in period[p] and space[period[p][c%90],p]]
            single = [c for c in choices if z-5<=c<=a+5]
            d.check(single or len(choices)>=2,"cannot bridge gap")
            for c in single[:1] or [choices[0],choices[-1]]:
                key = period[p][c%90],p
                owners[key].append(g)
                space[key] -= 1

    left = [45-len(seq) for seq in samples]
    for group in owners.values():
        for g in group:
            left[g] -= 1
    for j,p in sorted(busy,key=space.get):
        group = owners[j,p]
        available = [g for g in range(p,1250,4) if left[g]>0 and g not in group]
        available.sort(key=lambda g:-left[g])
        for g in available[:space[j,p]]:
            group.append(g)
            left[g] -= 1
    d.check(not any(left),"incomplete busy assignment")
    for (j,p),slots in busy.items():
        c = cycles[j,p]
        for row,g in zip(slots,owners[j,p],strict=True):
            row.update(id=str(g),cycle=str(c))


def allocate(rows):
    masks,_ = d.verify(rows)
    blocks = {}
    for p in range(4):
        low = [i for i in range(306,1250) if i%4==p]
        centers = range(p,306,4)
        large = len(low)//2-len(centers)
        for i,h in enumerate(centers):
            n = 4 if i<large else 2
            group,low = low[:n],low[n:]
            d.check(all(masks[g]==masks[group[0]] for g in group),"different base")
            d.check(masks[group[0]] & ~masks[h]==0,"missing base")
            blocks[h] = [h]+group

    # All 16 optional non-busy samples can be shared within the block.
    samples = [[] for _ in masks]
    busy = defaultdict(list)
    free,shift = Counter(),Counter()
    base,full = [],[]
    for row in rows:
        item = dict(row,layer="public")
        if row["kind"]=="pose":
            h,c,j = (int(row[k]) for k in ("id","cycle","period"))
            if h>=306 or masks[blocks[h][1]]>>c & 1:
                item["layer"] = "base"
                samples[h].append(c)
            elif int(row["start_ns"]) >= (25*j+20)*d.MS:
                group = blocks[h]
                g = group[free[h]%len(group)]
                free[h] += 1
                item.update(id=str(g),layer="bonus")
                samples[g].append(c)
            else:
                p = h%4
                if j==5 and p<2:
                    shift[p] += 1
                    if shift[p]<=12:
                        p = 3-p
                    elif shift[p]<=22:
                        continue
                item["layer"] = "bonus"
                busy[j,p].append(item)
        if item["layer"]!="bonus":
            base.append(item)
        full.append(item)
    d.check(free==Counter({h:16 for h in blocks}),"optional non-busy count")
    fill_busy(samples,busy)
    d.verify(base,34)
    d.verify(full,45)
    return base,full


def timelines(rows):
    times = [[] for _ in range(1250)]
    for r in rows:
        if r["kind"]=="pose":
            times[int(r["id"])].append((int(r["cycle"]),int(r["start_ns"])))
    return times


def loss_limits(full,e):
    """One action-only outage hitting at most e packets, and gap after e losses."""
    safe,gap = 10**9,0
    for seq in timelines(full):
        times = [t for _,t in seq]
        cyclic = times+[t+10**9 for t in times[:e+1]]
        for i,t in enumerate(times):
            safe = min(safe,cyclic[i+e]-t-596*8)
            gap = max(gap,cyclic[i+e+1]-t)
    return safe,gap


def gaps(rows):
    misses = Counter()
    gap = 0
    for seq in timelines(rows):
        cyclic = seq[1:]+[(seq[0][0]+90,seq[0][1]+1000*d.MS)]
        misses[max(b-a-1 for (a,_),(b,_) in zip(seq,cyclic))] += 1
        gap = max(gap,max(b-a for (_,a),(_,b) in zip(seq,cyclic)))
    return dict(misses),gap


if __name__=="__main__":
    with open(sys.argv[1],encoding="ascii") as stream:
        base,full = allocate(list(csv.DictReader(stream)))
    if sys.argv[2:]==["--emit"]:
        writer = csv.DictWriter(sys.stdout,fieldnames=full[0].keys(),lineterminator="\n")
        writer.writeheader()
        writer.writerows(full)
    else:
        for plan in (base,full):
            misses,gap = gaps(plan)
            print(dict(Counter(r["layer"] for r in plan)),"max gap ns",gap,"miss runs",misses)
        for e in (1,2,5,10,11):
            print("losses, single outage ns, max gap ns",e,*loss_limits(full,e))
