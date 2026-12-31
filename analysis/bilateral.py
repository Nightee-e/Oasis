"""Keep each old optional source/receiver group for both fixed grant patterns."""
from collections import Counter
from pathlib import Path
import csv
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"research"/"visibility"))
import optional_access as a
import optional_fair as f


def choose(ticks,parity,first):
    flow = f.Flow()
    rows = [r for tick in ticks for r in tick]
    radix = len(rows)+1
    nodes = {}
    offset = 2
    for j in (0,1):
        items = [r for r in rows if not j or r.slot in parity]
        keep = {r.group for r in items if not r.blocked}
        for g,n in Counter(r.group for r in items).items():
            node = offset
            offset += 1
            nodes[j,g] = node
            dest = nodes[0,g] if j else 1
            # Old beneficiaries cannot lose their last batch. For others
            # charge once if the entire set of eligible jobs is blocked.
            flow.edge(node,dest,n-1)
            if g not in keep:
                flow.edge(node,dest,1,radix**(2 if first==j else 1))
    targets = {r.slot:nodes[int(r.slot in parity),r.group] for r in rows}
    return f.route(flow,ticks,targets,offset)


FIELDS = ("gate mask before after changed_slots replaced_batches left_min left_max "
          "left_last right_enabled right_gain total_gain new_groups").split()


def build(result,src,dst):
    dst.mkdir()
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(FIELDS)
    with (dst/"nested-service.csv").open("x",newline="",encoding="ascii") as stream:
        service = csv.writer(stream,lineterminator="\n")
        service.writerow(f.m["FIELDS"])
        for gate in ("early","original"):
            data,plan,rows,ticks,_ = f.prepare(result,src,dst,gate)
            jobs = {x.slot for t in ticks for x in t}
            parity = {i for i in jobs if (plan[i]%a.K+plan[i]//a.K)%2==0}
            losses = choose(ticks,parity,0)
            reverse = choose(ticks,parity,1)
            _,perm,held,cert = f.materialize(data,src,dst,gate,plan,rows,ticks,losses)
            service.writerow([gate,*cert])
            universe,old = a.masks(src,gate)
            compare,new = a.masks(dst,gate)
            f.check(universe==compare,"same optional IDs")
            for mixed,mask in enumerate((jobs,parity)):
                before,after = [a.groups(a.sender(ids) if mixed else ids) for ids in (old,new)]
                f.check(before<=after,"lost a group")
                f.check(after=={plan[i]%a.K for i in mask-losses},"round trip")
                f.check(len(after)==len({plan[i]%a.K for i in mask-reverse}),"competing maxima")
                gain = after-before
                hist = a.distribution([gain]) if mixed else {(len(gain),):a.HALF}
                enabled = sum((a.HALF+i)%3!=0 for i in range(a.HALF)) if mixed else a.HALF
                total = sum(n*k for (k,),n in hist.items())
                f.check(total==enabled*len(gain),"endpoint totals")
                last = sum(a.accepts(a.HALF-1,g) for g in gain) if mixed else len(gain)
                out.writerow([gate,("full","mixed")[mixed],len(before),len(after),
                              sum(i!=j for i,j in perm.items()),len(losses-held),
                              min(hist)[0],max(hist)[0],last,enabled,len(gain),total,
                              " ".join(map(str,sorted(gain)))])


if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("bilateral.py RESULT REPAIRED NEW_DIRECTORY")
    build(*map(Path,sys.argv[1:]))
