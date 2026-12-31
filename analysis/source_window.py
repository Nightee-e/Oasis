"""One-way S to C delivery through A/B. Offline upper delays and external grants."""
import csv
from dataclasses import dataclass
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage_burst import margin
from stage_envelope import NS, BURST, ceildiv
from stage_reserve import require

MS = 10**6
STEP = 25*MS
COUNT = 16
LIMIT = 50*MS


@dataclass(frozen=True)
class Hop:
    g: int
    origin: str
    target: str
    slot: int


def plan(route, h, stop=COUNT):
    """All times relative to the start of the handoff window."""
    require(route in ("fan", "via") and h > 0 and 0 <= stop <= COUNT, "bad plan")
    hops = []
    for g in range(COUNT):
        t = g*STEP
        if g >= stop:
            # Only one surviving opportunity, S has agreed to supply B directly.
            hops.extend([Hop(g, "S", "B", t), Hop(g, "B", "C", t+h)])
            continue
        hops.extend([Hop(g, "S", "A", t), Hop(g, "A", "C", t+h)])
        if route == "fan":
            hops.extend([Hop(g, "S", "B", t), Hop(g, "B", "C", t+h)])
        else:
            hops.extend([Hop(g, "A", "B", t+h), Hop(g, "B", "C", t+2*h)])
    return sorted(hops, key=lambda e: (e.slot, e.g, e.origin, e.target))


def covered(hops, jitter, delay, grants, source, versions, crash=None):
    """Conservative receipts under a common timebase. No retry, no grant inference.

    A grant is a continuous [start,end) interval for the node on this stream,
    including use, receipt and forwarding on the explicitly allowed plan.
    Crash means no further work on the failed node. A sent packet can finish.
    """
    require(jitter >= 0 and delay >= 0, "negative time")
    know = {(g, "S"): (g*STEP, g*STEP) for g in range(COUNT)}
    first = [dict() for _ in range(COUNT)]
    for edge in hops:
        g, u, v, t = edge.g, edge.origin, edge.target, edge.slot
        if (g, u) not in know or u not in grants or v not in grants:
            continue
        earliest, ready = know[g, u]
        last_send, arrival = t+jitter, t+jitter+delay
        if ready > t or not (grants[u][0] <= earliest and last_send < grants[u][1]):
            continue
        if not (grants[v][0] <= t and arrival < grants[v][1]):
            continue
        if crash is not None:
            node, down = crash
            if (node == u and last_send >= down) or (node == v and arrival >= down):
                continue
        # A missing, stale or conflicting version cannot authorize a second route.
        # This is external validated evidence, never a new credential.
        if source.get(g) is None or versions.get((g, u, v)) != source[g]:
            continue
        if v == "C":
            if arrival <= g*STEP+LIMIT:
                first[g][u] = arrival-g*STEP
        else:
            require((g, v) not in know, "this template has one input per relay")
            know[g, v] = (t, arrival)
    return first


def streams(hops, shared):
    events = {}
    for job in hops:
        # Independently meter TX and RX. An extra physical cut can span senders.
        names = [job.origin+".tx", job.target+".rx"]
        if job.origin in shared:
            names.append("trunk")
        for resource in names:
            events.setdefault(resource, []).append(job.slot)
    return events


def allowance(slots, kib, width):
    """Equal charge that fits every perturbation in [0,width] on this resource."""
    require(kib > 0 and width >= 0, "resource")
    p = ceildiv(NS, kib*1024)
    lo, hi = 0, BURST+1
    while hi-lo > 1:
        q = (lo+hi)//2
        slack = margin([(at, q) for at in slots], p)
        if slack is None or slack >= width:
            lo = q
        else:
            hi = q
    return lo


def example(route, case, kib, jitter=MS, delay=4*MS):
    h = delay+jitter
    boundary = 8*STEP
    grants = {node: (0, NS) for node in "SABC"}
    stop = 8 if case == "planned" else COUNT
    if case in ("planned", "revoked"):
        grants["A"] = (0, boundary)
    crash = ("A", boundary) if case == "crash" else None
    hops = plan(route, h, stop)
    source = {g: ("world", 1, g, "original") for g in range(COUNT)}
    versions = {(e.g, e.origin, e.target): source[e.g] for e in hops}
    if case == "stale":
        versions[8, "S" if route == "fan" else "A", "B"] = source[7]
    delivered = [e for e in hops if not (case == "link_down" and e.origin == "A"
                                           and e.target == "C" and e.g >= 8)]
    receipts = covered(delivered, jitter, delay, grants, source, versions, crash)
    events = streams(hops, "SAB")
    quota = {r: allowance(slots, kib, h if r.endswith(".rx") else jitter)
             for r, slots in events.items()}
    return dict(route=route, case=case, kib=kib,
                covered=sum(bool(r) for r in receipts),
                dual=sum(len(r) == 2 for r in receipts),
                last_ns=max(t for r in receipts for t in r.values()),
                S_tx=quota["S.tx"], A_tx=quota["A.tx"], B_tx=quota["B.tx"],
                C_rx=quota["C.rx"], separate_B=min(q for r, q in quota.items() if r != "trunk"),
                pooled_B=min(quota.values()))


def scenarios():
    for k in (28, 56):
        for route in ("fan", "via"):
            for case in ("normal", "planned", "revoked", "crash", "link_down", "stale"):
                yield example(route, case, k)


def role_fees():
    """Two directions. Only added stage charges in 16 generations, no other stages."""
    from split_budget import exact
    from stage_burst import observations, poses, share
    prices = observations("all-kib")
    require(prices["pose"] == 24*1024, "changed baseline")
    slots = poses()
    trace = [(lap*NS+at, share(prices["pose"], 35, i))
             for lap in range(4) for i, at in enumerate(slots)]
    # Tuple entries are directed payload sends per generation, not charged ACKs.
    for k in (56, 80):
        p = ceildiv(NS, k*1024)
        for width in (0, 11):
            amount = exact(trace, p, jitter=width*MS)
            for sends in (1, 2, 3):
                yield dict(kib=k, spread_ms=width, sends=sends,
                           min_group_limit_B=amount, per_send_B=amount//sends,
                           steady_quote_Bps=prices["pose"]+40*333*sends)


if __name__ == "__main__":
    rows = list(role_fees() if sys.argv[1:] == ["--roles"] else scenarios())
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
