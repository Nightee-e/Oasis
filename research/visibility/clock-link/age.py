"""Invert a required transport tail and bound peak age under one erasure."""
import csv
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from cadence import G, N, ACTION, BYTE, MS, key, one, prepare, require

SECOND = 1000*MS


def inverse(cap,actions):
    # Ninth-ns margin for each reservation when constrained by a ceiling d
    # nominal generations away. The worst such margin suffices at each d.
    width = N//2+1
    intercept = [None]*width
    witnesses = [None]*width
    for g,c,gap in actions:
        raw = 8*MS-ACTION*BYTE-gap
        for d in range(width):
            a,b = (c+d)%N,(c-d)%N
            j = a if cap[g][a]<=cap[g][b] else b
            z = raw+9*cap[g][j]
            if intercept[d] is None or z<intercept[d]:
                intercept[d] = z
                witnesses[d] = g,c,j
    return intercept,witnesses


def minimum(intercept,target):
    if intercept[0]<9*target:
        return None
    return max([0]+[(9*target-v+9*d-1)//(9*d) for d,v in enumerate(intercept) if d])


def bound(intercept,step):
    return min(v+9*d*step for d,v in enumerate(intercept))//9


def peaks(plans,shifts):
    """Worst age in ceil(ns), excluding a common transmission-to-use bound.

    A delivery due at q can rely on the sample two reservations earlier
    until q in the one-erasure case. Both frequencies and mask are cyclic.
    """
    for title,rows in zip(("priority","fair","base"),plans):
        groups = [[] for _ in range(G)]
        for r in rows:
            if r[1]=="pose":
                g = r[2]
                groups[g].append((r[5]+9*shifts[g][key(r)],r[0]+ACTION*BYTE))
        for g in groups:
            g.sort()
            require(g[-1][0]<g[0][0]+SECOND and g[-1][1]<g[0][1]+SECOND,"circular order")
            require(all(a[0]<b[0] and a[1]<b[1] for a,b in zip(g,g[1:])),"order")
        bands = [("high",groups[:290]),("other",groups[290:])] if title=="priority" else [("all",groups)]
        for band,sets in bands:
            for loss in (0,1):
                age = max(finish - g[i-1-loss][0] + (SECOND if i<=loss else 0)
                          for g in sets for i,(_,finish) in enumerate(g))
                yield title,band,loss,(age+8)//9


def tables(plans,cap,actions):
    intercept,witness = inverse(cap,actions)
    for ns in (1_500_000,2_000_000,3_000_000,4_000_000,5_000_000,6_000_000,6_500_000,6_995_231,6_995_232):
        step = minimum(intercept,ns)
        if step is None:
            yield ns,"infeasible",None,None,None,None,None
        else:
            d = min(range(N//2+1),key=lambda d:intercept[d]+9*d*max(0,step-1))
            require(step==0 or bound(intercept,step-1)<ns,"not minimal")
            require(bound(intercept,step)>=ns,"not sufficient")
            yield ns,step,bound(intercept,step),d,*witness[d]


if __name__=="__main__":
    plans,cap,actions = prepare()
    out = csv.writer(sys.stdout,lineterminator="\n")
    if sys.argv[1:]==["--age"]:
        out.writerow(("policy","mode","band","loss","peak_before_tail_ns"))
        for tag,shifts in (("original",[[0]*N for _ in range(G)]),
                           ("fixed",one(cap,actions,0)[0]),
                           ("adjusted",one(cap,actions,4_500_000)[0])):
            for row in peaks(plans,shifts):
                out.writerow((tag,*row))
    elif not sys.argv[1:]:
        out.writerow(("tail_ns","least_step_ns","achieved_ns","distance","group","cycle","limiter"))
        out.writerows(tables(plans,cap,actions))
    else:
        raise SystemExit("use --age or no arguments")
