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



def dual_batches(reply, delay):
    """Integer ticks. Jobs represent a whole matching per packet."""
    _, even = port["batches"]("D",reply,delay,0)
    groups = port["head_groups"]("D",even)
    combined = [g[0] for g in groups.values()] + [j for j in even if j.hop > 7]
    return [(3*j.release, 3*j.deadline, j.count,j.size) for j in combined]


def dual_arcs(reply,delay,scale):
    """All relative demand cuts for a virtual shared calendar with phase bins."""
    cycle = PERIOD*scale
    n = 1500*scale
    span = (60-3*delay)*scale
    release = 3*delay*scale
    work = [(a*scale,d*scale,c,b) for a,d,c,b in dual_batches(reply,delay)]
    mean = (n*CAP-3*scale*sum(c*b for _,_,c,b in work))//(3*scale*BYTES*30)
    arcs = [Arc(i,(i-1)%cycle,0,-int(i==0),-1,-1,0) for i in range(cycle)]
    # Group windows by nominal sample residue at their start. For a fixed width
    # and residue retain just the largest synchronous load.
    for a in range(cycle):
        profile = [0]*(n+span+1)
        for start in range((a+release)%cycle,n,cycle):
            due = [0]*len(profile)
            for t,d,count,size in work:
                first = d-start + (n if t < start else 0)
                for i in range(first,len(due),n):
                    due[i] += count*size
            running = 0
            for i,v in enumerate(due):
                running += v
                if running > profile[i]:
                    profile[i] = running
        for w in range(DEADLINE*scale-release,len(profile)):
            sessions = a+w+release-DEADLINE*scale+1
            shifts,b = divmod(sessions,cycle)
            cap = (w*CAP-3*scale*(profile[w]+BYTES*(w<span)))//(3*scale*BYTES)
            # If room already fits every phase set at the mean bound skip it.
            if cap < mean*((w+release-DEADLINE*scale+cycle)//cycle):
                arcs.append(Arc(a,b,cap,shifts,0,w,profile[w]))
    return mean,arcs


def phases(reply,delay,scale=1):
    cycle = PERIOD*scale
    k,arcs = dual_arcs(reply,delay,scale)
    while True:
        path = violation(arcs,k,cycle)
        if not path:
            break
        k = sum(e.cap for e in path)//sum(e.shifts for e in path)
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
