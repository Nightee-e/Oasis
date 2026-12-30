"""Necessary bounds for a fixed periodic choice of 60 Hz sample phases.

The phase distribution is unconstrained within [0, 50/3) ms, even fractional.
A cycle of interval constraints gives a small independently checkable witness.
"""
from itertools import product
from pathlib import Path
from runpy import run_path
from typing import NamedTuple

egress = run_path(str(Path(__file__).with_name("shared_egress.py")))
port = run_path(str(Path(__file__).with_name("port_calendar.py")))
PERIOD, BYTES, CAP, DEADLINE = 50, 160, 125000, 24


class Arc(NamedTuple):
    a: int
    b: int
    cap: int
    shifts: int
    start: int
    end: int
    work: int


def setup(mode, reply, delay, incoming=False, region=2):
    period, s, f = egress["load"](region,mode,reply,incoming=incoming)
    length = 1000 if mode == "T" else 500
    jobs = [port["Batch"](t,t+j.deadline//3-delay,0,0,j.kind,j.count,j.size)
            for group, step, shift in ((s,period//3,0),(f,500,14))
            for j in group
            for t in range((j.phase//3+shift+delay)%step,length,step)]
    return length, jobs


def constraints(mode, reply, delay, incoming=False, grid=False, region=2):
    """Build a subset of necessary inequalities, in integer thirds of a ms."""
    n,jobs = setup(mode, reply, delay, incoming, region)
    average = (CAP*n-sum(j.work for j in jobs))*PERIOD//(BYTES*n*3)
    arcs = {(i,(i-1)%PERIOD, -int(i==0)): Arc(i,(i-1)%PERIOD,0,-int(i==0),-1,-1,0)
            for i in range(PERIOD)}
    for s,t,work in port["jobs_in_windows"](n,jobs):
        u,v = 3*(s-delay),3*t-DEADLINE+int(grid)
        cap = ((t-s)*CAP-work)//BYTES
        if v < u:
            continue
        a,b = u%PERIOD, v%PERIOD
        shifts = v//PERIOD-u//PERIOD
        key = a,b,shifts
        if key not in arcs or cap < arcs[key].cap:
            arcs[key] = Arc(a,b,cap,shifts,s,t,work)
    return average, list(arcs.values())


def violation(arcs,k, vertices=PERIOD):
    """Negative cycle, or None if these particular necessary conditions allow k."""
    best = {}
    for e in arcs:
        weight = e.cap-e.shifts*k
        key = e.a,e.b
        if key not in best or weight < best[key][0]:
            best[key] = (weight,e)
    dist = [0]*vertices
    parent = [None]*vertices
    for _ in range(vertices):
        at = None
        for weight,e in best.values():
            candidate = dist[e.a]+weight
            if dist[e.b] > candidate:
                at = e.b
                dist[at] = candidate
                parent[at] = e
        if at is None:
            return None
    for _ in range(vertices):
        at = parent[at].a
    cycle = []
    begin = at
    while True:
        edge = parent[at]
        cycle.append(edge)
        at = edge.a
        if at == begin:
            return cycle[::-1]


def bound(*args, **kwargs):
    limit,arcs = constraints(*args, **kwargs)
    proof = []
    while True:
        witness = violation(arcs,limit)
        if witness is None:
            return limit,proof
        shifts = sum(e.shifts for e in witness)
        cap = sum(e.cap for e in witness)
        if shifts <= 0 or cap >= limit*shifts:
            raise ValueError("bad cycle")
        proof = witness
        limit = cap//shifts



def dual_batches(reply, delay, fold=False):
    """Integer ticks. Jobs represent a whole matching per packet."""
    _, even = port["batches"]("D",reply,delay,0)
    groups = port["head_groups"]("D",even)
    combined = [g[0] for g in groups.values()] + [j for j in even if j.hop > 7]
    jobs = [(3*j.release,3*j.deadline,j.count,j.size) for j in combined]
    if fold:
        if reply != 64:
            raise ValueError("folding requires same-size replies and feedback")
        # Three pairs of consecutive upward reports can carry the whole A head
        # reply of the intervening stage. Keep the intersection of both windows.
        for t in (125,175,225):
            jobs.remove((3*(t+delay),3*(t+20),10,64))
            for u in (t-11,t+14):
                jobs.remove((3*(u+delay),3*(u+20),10,64))
                jobs.append((3*(max(t,u)+delay),3*(min(t,u)+20),10,64))
    return jobs


def grid_shape(hz,scale):
    if hz not in (60,90):
        raise ValueError("unsupported sample rate")
    return (3*scale,50*scale) if hz == 60 else (9*scale,100*scale)


def dual_arcs(reply,delay,scale,rate=1000,size=BYTES,fold=False,hz=60,spread=False,ready_ticks=None):
    """All relative demand cuts for a virtual shared calendar with phase bins."""
    if (type(rate) is not int or rate <= 0 or type(size) is not int or not 1 <= size <= 1500
            or type(scale) is not int or scale < 1):
        raise ValueError("invalid rate or friend size")
    tick,cycle = grid_shape(hz,scale)
    n = 500*tick
    span = (20-delay)*tick
    release = delay*tick if ready_ticks is None else ready_ticks
    if type(release) is not int or not delay*tick <= release < 8*tick:
        raise ValueError("invalid action readiness")
    work = [(a*(tick//3),d*(tick//3),c,b) for a,d,c,b in dual_batches(reply,delay,fold)]
    capacity = 125*rate
    mean = (n*capacity-tick*sum(c*b for _,_,c,b in work))//(tick*size*(hz//2))
    if mean < 0:
        raise ValueError("fixed traffic exceeds mean capacity")
    arcs = [Arc(i,(i-1)%cycle,0,-int(i==0),-1,-1,0) for i in range(cycle)]
    if spread:
        # Headroom to stagger each bin into actions with one whole transmission
        # between adjacent starts, including both ends of every bin.
        for a in range(cycle):
            arcs.append(Arc(a,(a+1)%cycle,capacity//(tick*size),int(a+1 == cycle),0,1,0))
    # Group windows by nominal sample residue at their start. For a fixed width
    # and residue retain just the largest synchronous load.
    for a in range(cycle):
        profile = [0]*(n+span+1)
        for start in range((a+release)%cycle,n,cycle):
            due = [0]*len(profile)
            for t,d,count,charge in work:
                first = d-start + (n if t < start else 0)
                for i in range(first,len(due),n):
                    due[i] += count*charge
            running = 0
            for i,v in enumerate(due):
                running += v
                if running > profile[i]:
                    profile[i] = running
        for w in range(8*tick-release,len(profile)):
            sessions = a+w+release-8*tick+int(not spread)
            shifts,b = divmod(sessions,cycle)
            cap = (w*capacity-tick*(profile[w]+max(size,BYTES)*(w<span)))//(tick*size)-int(spread)
            # If room already fits every phase set at the mean bound skip it.
            if cap < mean*((w+release-8*tick+cycle)//cycle):
                arcs.append(Arc(a,b,cap,shifts,0,w,profile[w]))
    return mean,arcs


def phases(reply,delay,scale=1,rate=1000,size=BYTES,fold=False,hz=60,spread=False):
    _,cycle = grid_shape(hz,scale)
    k,arcs = dual_arcs(reply,delay,scale,rate,size,fold,hz,spread)
    while True:
        path = violation(arcs,k,cycle)
        if not path:
            break
        steps = sum(e.shifts for e in path)
        if steps <= 0 or sum(e.cap for e in path) < 0:
            raise ValueError("no feasible reserved service")
        k = sum(e.cap for e in path)//steps
    f = [0]*cycle
    for _ in range(cycle):
        for e in arcs:
            f[e.b] = min(f[e.b],f[e.a]+e.cap-k*e.shifts)
    return k, [y-x for x,y in zip(f, f[1:]+[k+f[0]])]

if __name__ == "__main__":
    import json
    import sys
    for mode,fee,j in product(("D","T"),(64,6),(0,1)):
        result,path = bound(mode,fee,j)
        print(mode,fee,j,result,sum(e.shifts for e in path),
              [(e.start,e.end,e.cap) for e in path if e.start >= 0],file=sys.stderr)
        if mode == "D":
            scale = 2 if (fee,j) == (6,1) else 1
            k,q = phases(fee,j,scale)
            if k != result or min(q) < 0 or sum(q) != k:
                raise ValueError("check the construction")
            print(json.dumps(dict(reply=fee,delay=j,q=q),separators=(",",":")),flush=True)
