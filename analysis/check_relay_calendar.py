"""Compare the two implementations and run each Rust plan through governor."""
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import relay_guard as g
import relay_frontier as f


def cases():
    fixed, q = g.assumptions()
    for row in f.solve():
        k, loss = row["min_Bps"], row["target"]
        mode, repair = f.POLICIES[loss]
        calendar = g.Calendar.build(fixed, g.ceildiv(g.NS, k), g.BURST)
        for fault in g.faults():
            tickets = g.schedule(calendar, q, mode, 4, fault, repair)
            jobs = [(j.release, j.generation*g.STEP+g.SPARE, q) for j, *_ in tickets]
            yield (k, g.BURST, fixed, jobs), [t.at for t in tickets], True
        k -= 1
        calendar = g.Calendar.build(fixed, g.ceildiv(g.NS, k), g.BURST)
        for doubles in f.necessary(loss):
            jobs = [(i*g.STEP, i*g.STEP+g.SPARE, q)
                    for i in range(g.N) for _ in range(1+int(i in doubles))]
            gate = g.Gate(calendar)
            yield (k, g.BURST, fixed, jobs), [gate.place(*j) for j in jobs], False


def check(binary):
    examples = list(cases())
    lines = "".join(json.dumps(data)+"\n" for data, _, _ in examples)
    out = subprocess.run([binary], input=lines, text=True, stdout=subprocess.PIPE, check=True)
    reports = out.stdout.splitlines()
    g.require(len(reports) == len(examples), "incomplete result")
    tasks = accepted = full = 0
    for i, (result, (data, expected, feasible)) in enumerate(zip(reports, examples)):
        slots = json.loads(result)
        g.require(slots == expected, f"Rust and Python differ at case {i}")
        g.require((None not in slots) == feasible, f"wrong threshold result at case {i}")
        tasks += len(slots)
        accepted += len(data[2])+sum(slot is not None for slot in slots)
        full += int(feasible)
    print(f"{full} feasible, {len(examples)-full} infeasible, {tasks} decisions, "
          f"{accepted} accepted fixed and optional charges checked by governor")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("pass the path to the compiled relay_calendar example")
    check(sys.argv[1])
