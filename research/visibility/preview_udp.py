"""Paired loopback writes with strict deadline observations. See preview-udp.md."""
import argparse
import json
from pathlib import Path
import runpy
import time

early = runpy.run_path(str(Path(__file__).with_name("deadline_preview.py")))
live, P, D, N = (early[k] for k in ("live", "P", "D", "N"))
udp, require, release = (live[k] for k in ("udp", "require", "release"))


class Preview:
    """Keep future reads in a separate input buffer. Decide only from the cutoff."""

    def __init__(self, rate):
        self.rule = early["Decision"](rate)
        self.plan = self.rule.plan
        self.reads = {}
        self.decisions = []
        self.queue = []
        self.batches = []
        self.previous_latest = None
        self.state = None

    def receive(self, g, stamp, data):
        require(0 <= g < N and stamp >= g*P, "bad read")
        if stamp <= g*P+D:
            self.reads.setdefault(g, (stamp, data))

    def poll(self, t, start, clock):
        while self.rule.g < N and self.rule.g*P+D < t:
            g = self.rule.g
            received = g in self.reads
            seen = g+1 in self.reads and self.reads[g+1][0] <= g*P+D
            target = self.rule.commit(received, seen)
            alarm = None
            if received:
                self.previous_latest, _ = self.plan.step(g, self.previous_latest)
                if target is None:  # No stable path remains possible.
                    target = self.previous_latest
                alarm = (target+self.plan.scale-1)//self.plan.scale
                self.queue.append((alarm, g))
            self.decisions.append([clock()-start, int(seen), alarm])
        written = []
        while self.queue and self.queue[0][0] <= t:
            _, g = self.queue.pop(0)
            self.state = self.reads.pop(g)[1]
            written.append(g)
        if written:
            self.batches.append([clock()-start, written])
        wake = self.rule.g*P+D+1 if self.rule.g < N else None
        if self.queue and (wake is None or self.queue[0][0] < wake):
            wake = self.queue[0][0]
        return wake


class Pair:
    def __init__(self, rate, first):
        self.latest = live["Consumer"](rate)
        self.preview = Preview(rate)
        self.order = (self.latest, self.preview) if not first else (self.preview, self.latest)

    def receive(self, g, stamp, data):
        for app in self.order:
            app.receive(g, stamp, data)

    def poll(self, t, start, clock):
        alarms = [app.poll(t, start, clock) for app in self.order]
        return min((alarm for alarm in alarms if alarm is not None), default=None)


def reconstruct(rate, reads, decisions):
    """Verify the cutoff, decision clock, promised generation and fallback target."""
    require(len(decisions) == N, "incomplete decisions")
    rule = early["Decision"](rate)
    plan = rule.plan
    ids = sorted(reads)
    latest = dict(zip(ids, plan.schedule(ids)[0]))
    failed = None
    previous = 0
    targets = {}
    for g, (at, bit, alarm) in enumerate(decisions):
        cutoff = g*P+D
        require(type(at) is int and at > cutoff and at >= previous, "bad decision clock")
        previous = at
        seen = g+1 in reads and reads[g+1] <= cutoff
        require(type(bit) is int and bit == int(seen), "read beyond cutoff or ignored evidence")
        target = rule.commit(g in reads, seen)
        if not rule.possible and failed is None:
            failed = g
        if g not in reads:
            require(alarm is None, "release with no timely data")
            continue
        if failed is not None:
            target = latest[g]
        require(target <= latest[g], "target later than latest")
        expected = (target+plan.scale-1)//plan.scale
        require(type(alarm) is int and alarm == expected, "wrong release target")
        targets[g] = expected
    return targets, failed


def analyze(record):
    base = live["analyze"](record)
    reads = release["first_reads"](record["hops"])
    decisions = record["decisions"]
    targets, failed = reconstruct(record["rate"], reads, decisions)
    stamps = release["flatten"](record["preview"], targets)
    require(all(t >= decisions[g][0] for g, t in stamps.items()), "written before decision")
    metrics = release["metrics"](stamps, reads, record["generated"][live["WARM"]:], targets)
    frames = live["phase"]["phase_range"](list(stamps.values()), 90)
    changes = {t: g for g, t in stamps.items()}
    times = list(changes)
    over = [[changes[a], changes[b]] for a, b in zip(times, times[1:])
            if (b-a)*90 > 4*live["phase"]["B"]]
    require(bool(over) == bool(frames["over_width"]), "inconsistent phase range")
    late_bits = [g for g, (at, _, _) in enumerate(decisions)
                 if g+1 in reads and g*P+D < reads[g+1] <= at]
    return dict(first=base["first"], case=base["case"], rate=base["rate"],
                on_time=base["on_time"], payload_bytes=base["payload_bytes"],
                stable=base["stable"], rejected_at=failed, late_next_at_decision=late_bits,
                target_wait_sum_ns=sum(t-reads[g] for g, t in targets.items()),
                latest=dict(memory=base["memory"], frames=base["frames"],
                            over_four_frames=base["over_four_frames"]),
                preview=dict(memory=metrics, frames=frames, over_four_frames=over))


def check(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    require(len(lines) == len(list(live["trials"]())), "need twenty paired trials")
    for line, trial in zip(lines, live["trials"]()):
        row = json.loads(line)
        require(row["format"] == "preview-1", "wrong trace version")
        require((row["first"], row["case"], row["rate"]) == trial, "wrong trial order")
        yield analyze(row)


def run(path):
    require(time.get_clock_info("perf_counter").monotonic, "need monotonic clock")
    with path.open("x", encoding="utf-8") as stream:
        for first, case, rate in live["trials"]():
            pair = Pair(rate, first)
            gen, hops = udp["measure"](first, case, rate, pair, route_fn=live["routes"])
            row = dict(format="preview-1", first=first, case=case, rate=rate,
                       generated=gen, hops=hops, batches=pair.latest.batches,
                       breaks=pair.latest.breaks, decisions=pair.preview.decisions,
                       preview=pair.preview.batches)
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "check"))
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        run(args.trace)
    for row in check(args.trace):
        print(json.dumps(row, sort_keys=True))
