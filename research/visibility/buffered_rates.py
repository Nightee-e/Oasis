"""Fixed 40 Hz snapshots. Exact causal schedules and masked two-lane trace replay."""
import argparse
import json
from pathlib import Path
import runpy

phase = runpy.run_path(str(Path(__file__).with_name("frame_phase.py")))
release = phase["release"]
P, D, N, WARM = (release[k] for k in ("P", "D", "N", "WARM"))
require = release["require"]
# rate -> (generations per period, transmissions per lane)
PLANS = {45: (16, 9), 50: (8, 5)}


class Plan:
    """All timestamps in ticks of 1/scale ns until the final explicit rounding."""

    def __init__(self, rate):
        self.length, self.scale = PLANS[rate]
        self.slots = {k*self.length//self.scale for k in range(self.scale)}
        self.gap = self.length*P
        self.buffer = (self.scale-1)*P

    def routes(self, generation, first):
        return tuple(j ^ first for j in (0, 1)
                     if (generation-j) % self.length in self.slots)

    def deadline(self, generation):
        return (generation*P+D)*self.scale

    def step(self, generation, previous):
        """Latest legal release, with an explicit break if no delay can save this gap."""
        due = self.deadline(generation)
        target = due + self.buffer
        if previous is not None:
            target = min(target, previous+self.gap)
        return max(due, target), target < due

    def schedule(self, ids):
        previous = None
        breaks, times = [], []
        for pos, g in enumerate(ids):
            require(type(g) is int and g >= 0 and (not pos or ids[pos-1] < g), "bad order")
            previous, missed = self.step(g, previous)
            if missed:
                breaks.append(g)
            times.append(previous)
        return times, breaks

    def rounded(self, times):
        return [(t+self.scale-1)//self.scale for t in times]


def mask(record, rate):
    """Delete unscheduled paths from a dual trial. Do not resimulate the network."""
    require(record["mode"] == "dual", "need both paths in the source trace")
    plan = Plan(rate)
    first = record["first"]
    selected, ids, stable = 0, [], {0, 1}
    for g, row in enumerate(record["hops"][WARM:]):
        keep = plan.routes(g, first)
        selected += len(keep)
        arrived = {p for p in keep if any(delay <= D for delay, _ in row[p][3])}
        stable.difference_update(set(keep) - arrived)
        if arrived:
            ids.append(g)
    times, breaks = plan.schedule(ids)
    if stable:
        require(not breaks, "gap bound broken despite a stable lane")
    rounded = phase["phase_range"](plan.rounded(times), 90)
    gaps = [b-a for a, b in zip(times, times[1:])]
    waits = [t-plan.deadline(g) for g, t in zip(ids, times)]
    return dict(first=first, case=record["case"], rate=rate, planned=selected,
                accepted=len(ids), stable=sorted(stable), breaks=breaks,
                missing_head=ids[0] if ids else N, missing_tail=N-1-ids[-1] if ids else N,
                ticks_per_ns=plan.scale, max_gap_ticks=max(gaps, default=None),
                extra_wait_ticks=sum(waits), max_extra_ticks=max(waits, default=None),
                rounded_over_width=rounded["over_width"], rounded_over_count=rounded["over_count"],
                rounded_advances=rounded["advances"])


def replay(path):
    list(release["check"](path))
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record["mode"] == "dual":
            for rate in PLANS:
                yield mask(record, rate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path, nargs="+")
    args = parser.parse_args()
    for source in args.trace:
        for result in replay(source):
            print(json.dumps(dict(trace=source.name, **result), separators=(",", ":")))
