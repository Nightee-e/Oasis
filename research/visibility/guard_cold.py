"""Four-second cold replay, no threads or socket I/O. Compare two rounding conventions."""
import csv
from pathlib import Path
import sys
from typing import NamedTuple

B = 13888
T = 9000
NS = 9*B
TICK = B*1_000_000
WIDTH = 596*1_000_000
STEP = -(-WIDTH//NS)
INF = 10**30


class Job(NamedTuple):
    group: int
    optional: bool
    paid: int

    @property
    def lo(self):
        return -(-self.paid//NS)


def cold(root,gate,seconds=4):
    """Independently decode 11-bit fields and admit by nominal generation."""
    raw = (root/(gate+"-rotated.bin")).read_bytes()
    phase = (root/"phases.bin").read_bytes()
    counts = (root/"slots.bin").read_bytes()
    carry = list(map(int,(root/"carry.txt").read_text().split()))
    if (len(raw)!=154688 or raw[-1]>=16 or len(counts)!=T or sum(counts)!=112500
            or len(phase)!=1250 or max(phase)>=100 or len(carry)!=T):
        raise ValueError("calendar shape")
    for t in range(T*seconds+62):
        u = t%T
        if u==0:
            pos = 0
        if not 0<=carry[u]<320 or counts[u]>22:
            raise ValueError("tick")
        for k in range(counts[u]):
            byte,shift = divmod(pos*11,8)
            pos += 1
            g = int.from_bytes(raw[byte:byte+3],"little")>>shift & 2047
            if g==2047:
                continue
            if g>=1250:
                raise ValueError("group")
            lag = (t-phase[g])%100
            nominal = t-lag
            if lag>=63:
                raise ValueError("lag")
            if 0<=nominal<T*seconds:
                yield Job(g,lag>=54,(100+t)*TICK+carry[u]*1_000_000+(k+1)*WIDTH)


def bounds(rows):
    """Return both the exact-unit and rounded-nanosecond cuts for each option."""
    exact = integer = INF
    out = {}
    for i in range(len(rows)-1,-1,-1):
        r = rows[i]
        if r.optional:
            out[i] = exact,integer
        else:
            exact = (r.paid-WIDTH)//NS
            integer = r.lo-STEP
    return out


FIELDS = ("gate rule extra held impossible exact_risk pushed sum_ns max_ns "
          "chain chain_max_ns extra244 extra246").split()


def replay(rows,gate,rule):
    cuts = bounds(rows)
    last = recent = baseline = 0
    admitted = impossible = risk = pushed = total = peak = 0
    chain = worst = a = b = 0
    for i,r in enumerate(rows):
        lo = r.lo
        at = max(lo,last+STEP)
        if r.optional:
            raw,rounded = cuts[i]
            cap = {"off":INF,"exact":raw,"ns":rounded,"ns1":rounded}[rule]
            min_lag = int(rule=="ns1")
            impossible += lo+min_lag>cap
            at = max(at,lo+min_lag)
            if at>cap:
                continue
            risk += at>raw
            admitted += 1
            a += r.group==244
            b += r.group==246
        else:
            # Direct effect uses the last *observed* required release.
            direct = at-max(lo,recent+STEP)
            pushed += direct>0
            total += direct
            peak = max(peak,direct)
            recent = at
            # Recompute every prior required release as if extras never ran.
            baseline = max(lo,baseline+STEP)
            chain += at>baseline
            worst = max(worst,at-baseline)
        if at*NS>=r.paid+TICK:
            raise ValueError("job would miss its software gate")
        last = at
    if rule!="off" and (chain or pushed):
        raise ValueError("mandatory timing changed")
    return (gate,rule,admitted,len(cuts)-admitted,impossible,risk,pushed,total,peak,
            chain,worst,a,b)


def report(root):
    for gate,n,o in (("early",106932,838),("original",107430,686)):
        rows = list(cold(root,gate))
        if len(rows)!=4*(n+o) or sum(r.optional for r in rows)!=4*o:
            raise ValueError("wrong source calendar")
        for mode in ("off","exact","ns","ns1"):
            yield replay(rows,gate,mode)


if __name__=="__main__":
    w = csv.writer(sys.stdout,lineterminator="\n")
    w.writerow(FIELDS)
    w.writerows(report(Path(sys.argv[1])))
