"""Reserve 1,250 eight-slot groups. D64, J=1 for fixed work. Friend readiness variable."""
from pathlib import Path
from runpy import run_path

s = run_path(str(Path(__file__).with_name("sample_cuts.py")))
K = 1250


def distribution(arcs,peak):
    bounded = arcs+[s["Arc"](i,(i+1)%50,peak,int(i==49),0,0,0) for i in range(50)]
    if s["violation"](bounded,K):
        return None
    f = [0]*50
    for _ in range(50):
        for e in bounded:
            f[e.b] = min(f[e.b],f[e.a]+e.cap-K*e.shifts)
    q = [b-a for a,b in zip(f, f[1:]+[K+f[0]])]
    if min(q)<0 or max(q)>peak or sum(q)!=K:
        raise ValueError("bad distribution")
    return q


def schedule(ticks):
    _,arcs = s["dual_arcs"](64,1,1,size=168,ready_ticks=ticks)
    if s["violation"](arcs,K):
        return None
    lo,hi = 24,K
    while hi-lo>1:
        mid = (lo+hi)//2
        if distribution(arcs,mid) is None:
            lo = mid
        else:
            hi = mid
    return distribution(arcs,hi)


if __name__ == "__main__":
    for lag in (12,14):
        print(",".join(map(str,[lag,*schedule(lag)])))
