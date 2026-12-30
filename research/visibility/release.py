"""Causal two-hop playout audit. See release.md for clock and acceptance rules."""
import argparse
import json
import runpy
import time
from pathlib import Path

udp = runpy.run_path(str(Path(__file__).with_name("twin_udp.py")))
P, D, N, WARM = (udp[k] for k in ("STEP", "DEADLINE", "COUNT", "WARM"))
require = udp["require"]
require(D == 2 * P, "one-generation guard requires D = 2P")


def policies(mode):
    return ("fixed", "guard") if mode == "alternate" else ("fixed",)


class Consumer:
    """Two in-memory consumers sharing the same UDP reads, no future trace."""

    def __init__(self, mode):
        self.seen = set()
        self.pending = {kind: {} for kind in policies(mode)}
        self.state = {}
        self.batches = {kind: [] for kind in policies(mode)}

    def receive(self, i, stamp, data):
        require(i * P <= stamp, "read before planned generation")
        if stamp <= i * P + D and i not in self.seen:
            self.seen.add(i)
            for queue in self.pending.values():
                queue[i] = data

    def poll(self, t, start, clock):
        alarm = None
        for kind, queue in self.pending.items():
            due = []
            for i in queue:
                deadline = i * P + D
                ready = kind == "guard" and i+1 in self.seen
                # Do not advance past an unresolved predecessor until the
                # timestamp of its inclusive deadline has closed.
                if ready and i and i-1 not in self.seen and t == deadline-P:
                    deadline = t + 1
                    ready = False
                if ready or t >= deadline:
                    due.append(i)
                elif alarm is None or deadline < alarm:
                    alarm = deadline
            if due:
                due.sort()
                for i in due:
                    self.state[kind] = queue.pop(i)
                # Timestamp after the last in-memory state write of this batch.
                self.batches[kind].append([clock() - start, due])
        return alarm


def first_reads(hops):
    records = {}
    for i, lanes in enumerate(hops[WARM:]):
        copies = [d for lane in lanes if lane for d, _ in lane[3]]
        if copies and min(copies) <= D:
            records[i] = i * P + min(copies)
    return records


def ideal(reads, kind):
    """Independent target. Do not use this offline calculation in Consumer."""
    result = {}
    for i in sorted(reads):
        end = i * P + D
        result[i] = min(end, max(reads[i], reads.get(i+1, end))) if kind == "guard" else end
    return result


def flatten(batches, targets):
    stamps = {}
    for batch in batches:
        require(isinstance(batch, list) and len(batch) == 2, "invalid release batch")
        t, ids = batch
        require(type(t) is int and type(ids) is list and ids, "empty batch")
        for i in ids:
            require(type(i) is int and i in targets and i not in stamps, "unknown or repeated id")
            require(t >= targets[i], "release before the evidence or deadline")
            stamps[i] = t
    require(list(stamps) == sorted(targets), "missing release or rollback")
    require(list(stamps.values()) == sorted(stamps.values()), "clock regression")
    return stamps


def metrics(stamps, reads, gen, targets):
    # Two writes at the same instant cannot supply two distinct update times.
    changes = {stamp: i for i, stamp in stamps.items()}
    horizon = (N-1)*P + D
    instants = list(changes)
    end = max(horizon, instants[-1]) if instants else horizon
    gaps = [b-a for a, b in zip(instants, instants[1:])]
    boundaries = instants[1:] + [end]
    ages = [limit - i*P - gen[i] for i, limit in zip(changes.values(), boundaries)]
    slips = [t - targets[i] for i, t in stamps.items()]
    return dict(writes=len(stamps), advances=len(changes), merged=len(stamps)-len(changes),
                max_gap_ns=max(gaps, default=None), intervals_over_2P=sum(t > 2*P for t in gaps),
                peak_age_ns=max(ages, default=None), final_age_ns=ages[-1] if ages else None,
                head_ns=instants[0] if instants else horizon,
                tail_ns=end-instants[-1] if instants else horizon, overhang_ns=end-horizon,
                max_lag_ns=max(slips, default=None), lag_sum_ns=sum(slips),
                wait_sum_ns=sum(t-reads[i] for i, t in stamps.items()),
                writes_after_deadline=sum(t > i*P + D for i, t in stamps.items()))


def analyze(record):
    first, case, mode = (record[k] for k in ("first", "case", "mode"))
    gen, hops = record["generated"], record["hops"]
    base = udp["score"](first, case, mode, gen, hops)
    reads = first_reads(hops)
    require(len(reads) == base["on_time"], "first-read disagreement")
    summary = dict(first=first, case=case, mode=mode, on_time=base["on_time"],
                   missed_pairs=base["missed_pairs"], receipt_ok=base["service_ok"])
    live = record["version"] == 2
    if live:
        require(set(record["batches"]) == set(policies(mode)), "wrong consumers")
    for kind in policies(mode):
        target = ideal(reads, kind)
        require(list(target.values()) == sorted(target.values()), "ideal rollback")
        model = metrics(target, reads, gen[WARM:], target)
        if not base["missed_pairs"]:
            require(model["intervals_over_2P"] == 0, "ideal bound disproved")
        summary[kind + "_ideal"] = model
        if live:
            stamps = flatten(record["batches"][kind], target)
            observed = metrics(stamps, reads, gen[WARM:], target)
            if model["max_gap_ns"] is not None and observed["max_gap_ns"] is not None:
                require(observed["max_gap_ns"] <= model["max_gap_ns"] + observed["max_lag_ns"],
                        "ordered release lag bound disproved")
            summary[kind + "_live"] = observed
    return summary


def check(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    require(len(lines) == len(list(udp["plan"]())), "need 20 complete trials")
    version = None
    for line, trial in zip(lines, udp["plan"]()):
        record = json.loads(line)
        if version is None:
            version = record["version"]
        require(type(version) is int and version in (1, 2) and version == record["version"],
                "unknown or mixed trace versions")
        require((record["first"], record["case"], record["mode"]) == trial, "unexpected trial")
        require(("batches" in record) == (version == 2), "inconsistent trace")
        yield analyze(record)


def run(path):
    require(time.get_clock_info("perf_counter").monotonic, "need monotonic clock")
    with path.open("x", encoding="utf-8") as stream:
        for first, case, mode in udp["plan"]():
            consumer = Consumer(mode)
            gen, hops = udp["measure"](first, case, mode, consumer=consumer)
            record = dict(version=2, first=first, case=case, mode=mode,
                          generated=gen, hops=hops, batches=consumer.batches)
            print(json.dumps(record, separators=(",", ":")), file=stream, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "check"])
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        run(args.trace)
    for row in check(args.trace):
        print(json.dumps(row, sort_keys=True))
