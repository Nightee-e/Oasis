"""Earliest guaranteed release when committing at the receipt deadline."""
import argparse
from functools import lru_cache
import json
from pathlib import Path
import runpy

live = runpy.run_path(str(Path(__file__).with_name("buffered_udp.py")))
P, D, N = (live[k] for k in ("P", "D", "N"))
plans, require = live["plans"], live["require"]
BOTH = frozenset((0, 1))


@lru_cache(maxsize=None)
def offset(rate, slot, possible, preview):
    """Logical A, B lanes, times in 1/scale ns. One period suffices."""
    plan = plans[rate]
    require(0 <= slot < plan.length and possible and possible <= BOTH, "invalid state")
    wait = 0
    for lane in possible:
        k = 0
        for delta in range(1, plan.length+1):
            if (delta == 1 and preview) or lane in plan.routes(slot+delta, 0):
                k += 1
                wait = max(wait, delta*P*plan.scale-k*plan.gap)
    require(wait <= plan.buffer, "infeasible release window")
    return wait


class Decision:
    """Call once at each deadline. Copies' lane identities are not inputs."""

    def __init__(self, rate):
        self.rate = rate
        self.plan = plans[rate]
        self.possible = BOTH
        self.g = 0
        self.promised = False

    def commit(self, received, preview):
        g = self.g
        require(not self.promised or received, "already observed next generation disappeared")
        self.promised = preview
        self.g += 1
        if not received:
            self.possible = self.possible.difference(self.plan.routes(g, 0))
        if not received or not self.possible:
            return None
        wait = offset(self.rate, g % self.plan.length, self.possible, preview)
        return self.plan.deadline(g) + wait


def schedule(rate, reads, use_preview=True):
    decision = Decision(rate)
    result = {}
    for g in range(N):
        at = g*P+D
        seen = g in reads and reads[g] <= at
        preview = use_preview and g+1 in reads and reads[g+1] <= at
        target = decision.commit(seen, preview)
        if not decision.possible:
            return None, g
        if target is not None:
            result[g] = target
    return result, None


def metrics(plan, targets, reads):
    times = list(targets.values())
    gaps = [b-a for a, b in zip(times, times[1:])]
    require(all(0 < gap <= plan.gap for gap in gaps), "internal gap exceeded")
    require(all(plan.deadline(g) <= t <= plan.deadline(g)+plan.buffer
                for g, t in targets.items()), "release outside allowed window")
    waits = [t-reads[g]*plan.scale for g, t in targets.items()]
    frames = live["phase"]["phase_range"](plan.rounded(times), 90)
    return dict(wait_sum_ticks=sum(waits), max_gap_ticks=max(gaps, default=None),
                max_wait_ticks=max(waits, default=None), rounded_width=frames["over_width"])


def compare(record):
    rate = record["rate"]
    plan = plans[rate]
    reads = live["release"]["first_reads"](record["hops"])
    ids = sorted(reads)
    row = dict(first=record["first"], case=record["case"], rate=rate, accepted=len(ids),
               ticks_per_ns=plan.scale)
    early, failed = schedule(rate, reads)
    row["rejected_at"] = failed
    if failed is not None:
        return row
    blind, _ = schedule(rate, reads, False)
    latest, breaks = plan.schedule(ids)
    require(not breaks and list(early) == list(blind) == ids, "inconsistent histories")
    require(all(early[i] <= blind[i] <= t for i, t in zip(ids, latest)), "timing order")
    row.update(latest=metrics(plan, dict(zip(ids, latest)), reads),
               blind=metrics(plan, blind, reads), preview=metrics(plan, early, reads))
    return row


def replay(path):
    list(live["check"](path))
    for line in path.read_text(encoding="utf-8").splitlines():
        yield compare(json.loads(line))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    for row in replay(args.trace):
        print(json.dumps(row, separators=(",", ":")))
