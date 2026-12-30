"""Regenerate the 12 dual calendars read by dual_runtime.rs. Offline only."""
from itertools import product
from pathlib import Path
from runpy import run_path
import json

root = Path(__file__).resolve().parent
s = run_path(str(root/"sample_cuts.py"))
K = 10_000


def limits(reply, delay):
    """Necessary bounds on integer Mbit/s and integer billed action bytes."""
    n, jobs = s["setup"]("D", reply, delay)
    total = sum(j.work for j in jobs)
    numerator = total + K*160*30
    min_mbps = (numerator+125*n-1)//(125*n)
    # The two-phase demand witness also limits bandwidth at fixed size.
    _, proof = s["bound"]("D", reply, delay)
    capacity = sum((e.end-e.start)*125000-e.work for e in proof if e.start >= 0)
    max_bytes = capacity//(K*sum(e.shifts for e in proof))
    if (reply,delay) == (64,1):
        fixed = sum(j.work for j in jobs for lap in (0,n)
                    if 451 <= j.release+lap and j.deadline+lap <= 545)
        if fixed != 9640960:
            raise ValueError("unexpected 94 ms witness")
        numerator = fixed+5*160*K
        min_mbps = max(min_mbps, (numerator+94*125-1)//(94*125))
    return min_mbps, max_bytes


def plan():
    for row in map(json.loads, (root/"dual-phases.jsonl").read_text().splitlines()):
        yield row["reply"],row["delay"],1000,160,0,row["q"]
    for reply, delay in product((64,6),(0,1)):
        rate, size = limits(reply,delay)
        for mbps, charge in ((rate,160),(1000,size)):
            fold = (reply,delay,charge) == (64,0,160)
            k,q = s["phases"](reply,delay,1,mbps,charge,fold)
            if k < K or min(q) < 0 or sum(q) != k:
                raise ValueError(("insufficient",reply,delay,mbps,charge,k))
            # Retain exactly K colours. Deletion only reduces interval demands.
            for i in range(len(q)):
                remove = min(q[i],k-K)
                q[i] -= remove
                k -= remove
            yield reply,delay,mbps,charge,int(fold),q


def lines():
    for reply,delay,rate,size,fold,q in plan():
        yield ",".join(map(str,[reply,delay,rate,size,fold,*q]))


if __name__ == "__main__":
    print(*lines(),sep="\n")
