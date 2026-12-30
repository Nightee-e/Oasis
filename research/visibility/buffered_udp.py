"""Actual sparse two-lane sends and scheduled in-memory writes. Loopback only."""
import argparse
import json
from pathlib import Path
import runpy
import time

math_model = runpy.run_path(str(Path(__file__).with_name("buffered_rates.py")))
phase, release, Plan = (math_model[k] for k in ("phase", "release", "Plan"))
udp, require = release["udp"], release["require"]
P, D, N, WARM = (release[k] for k in ("P", "D", "N", "WARM"))
plans = {rate: Plan(rate) for rate in (45, 50)}


def routes(i, rate, first):
    return plans[rate].routes(i, first)


def trials():
    for first, case, mode in udp["plan"]():
        yield first, case, 45 if mode == "dual" else 50


class Consumer:
    """Advance in generation order using only actual reads and the current time."""

    def __init__(self, rate):
        self.plan = plans[rate]
        self.g = 0
        self.previous = None
        self.pending = {}
        self.state = None
        self.batches = []
        self.breaks = []

    def receive(self, g, stamp, data):
        require(0 <= g < N and stamp >= g*P, "impossible read")
        if g >= self.g and stamp <= g*P+D:
            self.pending.setdefault(g, data)

    def poll(self, t, start, clock):
        written = []
        wake = None
        while self.g < N:
            g = self.g
            deadline = g*P+D
            if g not in self.pending:
                # No decision on absence until an inclusive deadline has closed.
                if t <= deadline:
                    wake = deadline+1
                    break
            else:
                target, missed = self.plan.step(g, self.previous)
                alarm = (target+self.plan.scale-1)//self.plan.scale
                if t < alarm:
                    wake = alarm
                    break
                if missed:
                    self.breaks.append(g)
                self.previous = target
                self.state = self.pending.pop(g)
                written.append(g)
            self.g += 1
        if written:
            self.batches.append([clock()-start, written])
        return wake


def analyze(record):
    first, case, rate = (record[k] for k in ("first", "case", "rate"))
    gen, hops = record["generated"], record["hops"]
    transport = udp["score"](first, case, rate, gen, hops, route_fn=routes)
    reads = release["first_reads"](hops)
    require(len(reads) == transport["on_time"], "first-read disagreement")
    plan = plans[rate]
    ids = sorted(reads)
    times, breaks = plan.schedule(ids)
    require(record["breaks"] == breaks, "unreported schedule break")
    targets = dict(zip(ids, plan.rounded(times)))
    stamps = release["flatten"](record["batches"], targets)
    ideal = phase["phase_range"](list(targets.values()), 90)
    live = phase["phase_range"](list(stamps.values()), 90)
    metrics = release["metrics"](stamps, reads, gen[WARM:], targets)
    stable = {0, 1}
    for row in hops[WARM:]:
        for lane, entry in enumerate(row):
            if entry is not None and not any(delay <= D for delay, _ in entry[3]):
                stable.discard(lane)
    require(not stable or not breaks, "stable lane with impossible schedule")
    visible = {t: g for g, t in stamps.items()}
    changes = list(visible)
    violations = [[visible[a], visible[b]] for a, b in zip(changes, changes[1:])
                  if (b-a)*90 > 4*phase["B"]]
    require(bool(violations) == bool(live["over_width"]), "phase/clock disagreement")
    return dict(first=first, case=case, rate=rate, stable=sorted(stable), breaks=breaks,
                on_time=len(ids), source=transport["source_packets"],
                forwarded=transport["relay_packets"], payload_bytes=transport["payload_bytes"],
                stopped=transport["stopped"], missing=transport["unobserved_legs"],
                unscheduled=transport["unscheduled"], late_first=transport["late_first"],
                unseen=transport["unseen"], ideal_rounded=ideal, frames=live,
                over_four_frames=violations, memory=metrics)


def check(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    require(len(lines) == len(list(trials())), "need complete trial set")
    for line, expected in zip(lines, trials()):
        record = json.loads(line)
        require(record["format"] == "buffered-1", "wrong trace format")
        require((record["first"], record["case"], record["rate"]) == expected,
                "trial order mismatch")
        yield analyze(record)


def run(path):
    require(time.get_clock_info("perf_counter").monotonic, "need monotonic clock")
    with path.open("x", encoding="utf-8") as stream:
        for first, case, rate in trials():
            consumer = Consumer(rate)
            gen, hops = udp["measure"](first, case, rate, consumer, route_fn=routes)
            record = dict(format="buffered-1", first=first, case=case, rate=rate,
                          generated=gen, hops=hops, batches=consumer.batches,
                          breaks=consumer.breaks)
            print(json.dumps(record, separators=(",", ":")), file=stream, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "check"))
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        run(args.trace)
    for row in check(args.trace):
        print(json.dumps(row, sort_keys=True))
