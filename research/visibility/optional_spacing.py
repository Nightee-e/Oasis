"""Periodic software release certificates. All wall-clock quantities are integer ns."""
from pathlib import Path
from runpy import run_path
from typing import NamedTuple
import csv
import sys

HERE = Path(__file__).resolve().parent
m = run_path(str(HERE/"nested_service.py"))
K,T,B,FEE,PHASE,check = (m[k] for k in ("K","T","B","FEE","PHASE","check"))
NS = 9*B
BYTE = 1_000_000
PERIOD = 1_000_000_000
SPACING = -(-FEE*BYTE//NS)


class Slot(NamedTuple):
    position: int
    optional: bool
    lo: int
    hi: int
    due: int


def mixed(group, generation):
    peer = 500_000+(499_999+group)%500_000
    return (group+generation)%2 == 0 and peer%3 != 0


def load(root, gate):
    def read(name):
        return (root/(name+".bin")).read_bytes()
    name = gate+"-rotated"
    counts = read("slots")
    carry = list(map(int,(root/"carry.txt").read_text().split()))
    starts = m["m"]["clock"](counts,carry)
    plan = m["ids"](read(name),starts,counts,read(name+"-bounds"))
    check(list(read("phases"))==list(PHASE),"phase")
    result = []
    for pos,(i,x) in enumerate(zip(plan,starts)):
        if i < 0:
            continue
        t,g = x//B,i%K
        n = t-(t-PHASE[g])%100
        opt = t-n>=54
        paid = (100*B+x+FEE)*BYTE
        lo = -(-paid//NS)
        hi = (paid+B*BYTE-1)//NS  # strict upper edge of the software gate
        due = (100+n+(63 if opt else 54))*B*BYTE//NS
        check(lo<=due and (not opt or hi<=due),"tail")
        result.append((Slot(pos,opt,lo,hi,due), opt and mixed(g,n//100)))
    return result


def forward(seq, spacing, period, delay):
    """Worst releases for an all-ready, all-required ordered subsequence."""
    if not seq or delay<0 or len(seq)*(spacing+delay)>period:
        return None
    last = seq[0].lo-spacing
    out = []
    for lap in (0,1):
        for r in seq:
            last = max(r.lo,last+spacing)+delay
            if last>r.hi or last>r.due:
                return None
            if lap:
                out.append(last)
        last -= period
    return out


def tolerance(seq, spacing, period):
    """Largest uniform response bound with every selected slot served."""
    low,high = -1,period//len(seq)-spacing+1
    while high-low>1:
        mid = (low+high)//2
        if forward(seq,spacing,period,mid) is None:
            high = mid
        else:
            low = mid
    return low


def limits(rows, spacing, period, delay=0):
    """Each option protects all following compulsory slots. Ignore other options."""
    base = [r for r in rows if not r.optional]
    stamps = forward(base,spacing,period,delay)
    if stamps is None:
        raise ValueError("mandatory layer infeasible")
    baseline = dict(zip((r.position for r in base),stamps))
    result = {}
    gate = both = None
    step = spacing+delay
    for shift in (period,0):
        for r in reversed(rows):
            if not r.optional:
                end = r.hi+shift
                gate = end if gate is None else min(end,gate-step)
                end = min(end,r.due+shift)
                both = end if both is None else min(end,both-step)
                next_slot = (baseline[r.position]+shift,r.hi+shift,r.due+shift)
            elif not shift:
                bound = min(r.hi,r.due)
                result[r.position] = tuple(min(bound,t-step) for t in (*next_slot,gate,both))
    return result


def screen(rows, spacing, period, delay):
    """Certify a maximum if all individually possible extras fit together."""
    caps = limits(rows,spacing,period,delay)
    base = [r for r in rows if not r.optional]
    stamps = forward(base,spacing,period,delay)
    selected,blocked = [],[]
    releases = iter(stamps)
    prior = stamps[-1]-period
    for r in rows:
        if not r.optional:
            prior = next(releases)
        elif max(r.lo,prior+spacing)+delay>caps[r.position][-1]:
            blocked.append(r)
            continue
        selected.append(r)
    # Fail closed when several individually valid options compete.
    if forward(selected,spacing,period,delay) is None:
        raise ValueError("individual upper bound not attained")
    return selected,blocked

def witness(rows, spacing, period, delay):
    """A concrete overload interval at delay+1, or a whole-period overload."""
    d = delay+1
    if len(rows)*(spacing+d)>period:
        return -1,-1,len(rows),len(rows)*(spacing+d)-period
    last = rows[0].lo-spacing
    for lap in (0,1):
        for r in rows:
            if r.lo>=last+spacing:
                start,length,anchor = r.position,0,r.lo
            length += 1
            last = max(r.lo,last+spacing)+d
            end = min(r.hi,r.due)
            if last>end:
                check(last==anchor+(length-1)*spacing+length*d,"interval")
                return start,r.position,length,last-end
        last -= period
        anchor -= period
    raise ValueError("no upper-bound witness")


HEADER = ("gate mode required options next_delay next_gate next_due chain_gate chain_either "
          "min_slack_ns max_cut_ns max_delay_ns start_pos end_pos length excess_ns "
          "min_tail_ns").split()


def audit(gate, mode, rows):
    required = [r for r in rows if not r.optional]
    opts = [r for r in rows if r.optional]
    caps = limits(rows,SPACING,PERIOD)
    counts = [sum(caps[r.position][k]<r.hi for r in opts) for k in range(5)]
    slack = min((caps[r.position][-1]-r.lo for r in opts), default=-1)
    cut = max((r.hi-caps[r.position][-1] for r in opts), default=0)
    d = tolerance(rows,SPACING,PERIOD)
    check(d>=0,"no complete schedule")
    proof = witness(rows,SPACING,PERIOD,d)
    earliest = forward(rows,SPACING,PERIOD,0)
    tail = min(r.due-at for r,at in zip(rows,earliest) if not r.optional)
    check(all(at<=caps[r.position][-1] for r,at in zip(rows,earliest) if r.optional),"guard")
    return gate,mode,len(required),len(opts),*counts,slack,cut,d,*proof,tail


def report(root):
    for gate in ("early","original"):
        plan = load(root,gate)
        for mode in ("base","mixed","all"):
            rows = [r for r,ok in plan if not r.optional or mode=="all" or mode=="mixed" and ok]
            yield audit(gate,mode,rows)


if __name__=="__main__":
    writer = csv.writer(sys.stdout,lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(report(Path(sys.argv[1])))
