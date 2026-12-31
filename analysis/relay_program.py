"""Compile the inductive reservation witness to a shared immutable dispatch table."""
import argparse
import csv
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import relay_guard as g
import relay_cycles as c

PREFIX = struct.Struct(">4sB3xII")
HEADS = struct.Struct(">33H")
NODE = struct.Struct(">IBBH")


def branches(row, fixed, q):
    calendar = g.Calendar.build(sorted((t % c.CYCLE, n) for t, n in fixed),
                                row["period_ns"], g.BURST)
    cases = c.plans(calendar, q, row["target"], row["initial_debt_ns"])
    for tickets, debt, _, _ in cases:
        g.require(debt <= row["initial_debt_ns"], "unstable debt")
        # bit 0 selects A/B, bit 1 keeps the charge but suppresses the send.
        yield [(t.at, t.job.generation, int(t.job.relay == "B") + 2*int(not t.sent))
               for t in tickets]


def compile_table(row, schedules):
    prefix = PREFIX.pack(b"ORP1", row["target"], row["min_Bps"], row["initial_debt_ns"])
    g.require(len(schedules) == 33 and g.faults()[0] is None, "branch count/order")
    nodes = {}
    heads = []
    for fault, schedule in zip(g.faults(), schedules):
        notice = (fault[0]+4)*g.STEP if fault else 0
        before = [t for t in schedule if t[0] < notice]
        g.require(before == [t for t in schedules[0] if t[0] < notice], "acausal branch")
        link = 0
        for at, generation, action in reversed(schedule[len(before):]):
            word = NODE.pack(at, generation, action, link)
            link = nodes.setdefault(word, len(nodes)+1)
        heads.append(link)
    return prefix + HEADS.pack(*heads) + b"".join(nodes)


def tables():
    fixed, q = g.assumptions()
    for row in c.solve():
        schedules = list(branches(row, fixed, q))
        yield row, schedules, compile_table(row, schedules)


def sizes():
    for row, schedules, data in tables():
        full = sum(map(len, schedules))
        nodes = (len(data)-PREFIX.size-HEADS.size)//NODE.size
        yield dict(target=row["target"], min_Bps=row["min_Bps"], tickets=full,
                   shared_nodes=nodes, shared_bytes=len(data), action_bytes_no_sharing=6*full)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=int, choices=(0, 1, 2),
                        help="emit one binary table to stdout instead of CSV")
    target = parser.parse_args().target
    if target is None:
        results = list(sizes())
        writer = csv.DictWriter(sys.stdout, fieldnames=list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    else:
        sys.stdout.buffer.write(next(data for row, _, data in tables() if row["target"] == target))
