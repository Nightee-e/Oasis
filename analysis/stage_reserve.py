"""Robust reciprocal stage appointments. Offline, no discovery or network.

HiGHS chooses counts of paired primary/standby offers. All totals use one
capacity unit per named resource. See stage-reserve.md for the lease contract.
"""
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Offer:
    name: str
    triggers: frozenset[str]
    cost: Mapping[str, int]


@dataclass(frozen=True)
class Demand:
    name: str
    maximum: int
    primary: tuple[str, ...]
    backups: tuple[str, ...]
    minimum: int = 0


@dataclass(frozen=True, order=True)
class Booking:
    demand: str
    primary: str
    backup: str = ""


def require(ok, problem):
    if not ok:
        raise ValueError(problem)


def model(limits, offers, requests, rule):
    """Return integral constraints in named rows, one column per booking."""
    require(rule in ("normal", "barrier", "staggered", "overlap"), "rule")
    require(limits and all(type(n) is int and n >= 0 for n in limits.values()), "budget")
    pool = {o.name:o for o in offers}
    require(len(pool)==len(offers) and all(pool), "offer identifiers")
    require(len({r.name for r in requests})==len(requests), "demand identifiers")
    for o in offers:
        require(o.triggers and all(o.triggers), "unknown failure set")
        require(o.cost and o.cost.keys() <= limits.keys(), "unknown resource")
        require(all(type(v) is int and v>0 for v in o.cost.values()), "cost")

    columns = []
    for r in requests:
        require(type(r.minimum) is int and type(r.maximum) is int
                and 0<=r.minimum<=r.maximum, "demand bounds")
        require(set(r.primary+r.backups)<=pool.keys(), "unknown offer")
        for p in sorted(set(r.primary)):
            if rule=="normal":
                columns.append(Booking(r.name,p))
            else:
                columns.extend(Booking(r.name,p,b) for b in sorted(set(r.backups))
                               if pool[p].triggers.isdisjoint(pool[b].triggers))

    def charge(order, event, link):
        old = pool[order.primary]
        a = old.cost.get(link,0)
        if event is None or event not in old.triggers:
            return a
        b = pool[order.backup].cost.get(link,0)
        if rule=="barrier":
            return b
        return max(a,b) if rule=="staggered" else a+b

    rows = []
    for r in requests:
        rows.append((("demand",r.name), r.minimum, r.maximum,
                     [int(order.demand==r.name) for order in columns]))
    events = [None]
    if rule!="normal":
        events.extend(sorted({f for o in offers for f in o.triggers}))
    for event in events:
        for link,cap in limits.items():
            row = [charge(order,event,link) for order in columns]
            if any(row):
                rows.append(((event,link),0,cap,row))
    return columns,rows


def audit(columns,rows,counts):
    require(len(counts)==len(columns) and all(type(n) is int and n>=0 for n in counts),
            "invalid counts")
    slack = {}
    for name,lo,hi,coeff in rows:
        used = sum(a*x for a,x in zip(coeff,counts))
        require(lo<=used<=hi,(name,lo,used,hi))
        slack[name] = hi-used
    return slack


def choose(limits,offers,requests,rule):
    """Maximize admitted count. None means infeasible. Solver errors propagate."""
    columns,rows = model(limits,offers,requests,rule)
    if not columns:
        return None if any(r.minimum for r in requests) else {}
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import csc_array

    matrix = csc_array([r[3] for r in rows],dtype=float)
    constraint = LinearConstraint(matrix,[r[1] for r in rows],[r[2] for r in rows])
    sol = milp([-1]*len(columns), integrality=1, bounds=Bounds(0,float("inf")),
               constraints=constraint, options={"mip_rel_gap":0.0})
    if sol.status==2:
        return None
    if sol.status!=0 or sol.x is None:
        raise RuntimeError(sol.message)
    counts = [int(round(x)) for x in sol.x]
    require(all(abs(a-b)<1e-6 for a,b in zip(counts,sol.x)), "fractional")
    audit(columns,rows,counts)
    require(abs(sol.fun+sum(counts))<1e-6,"objective")
    return {order:x for order,x in zip(columns,counts) if x}
