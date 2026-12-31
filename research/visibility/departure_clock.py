"""Pace the public fixture on one thread. No endpoint, socket, receiver or live data."""
import csv
from pathlib import Path
import sys
import time
import runpy

fixture = runpy.run_path(str(Path(__file__).resolve().parents[2]/"analysis"/"lan_pose.py"))
NS = 1000000000
SEGMENTS = ((34,0,136),(45,136,316),(90,316,676))
ORDER = ("single","staged","staged","single","staged","single","single","staged")
FIELDS = ("run", "mode", "hz", "calls", "sleeps", "cpu_ns",
          "within_025ms", "within_1ms", "within_1ms_wire_ready",
          "late50_ns", "late95_ns", "late_max_ns", "ready95_ns",
          "encode95_ns", "longest_late_run")


def wait(due, mode, clock=time.perf_counter_ns, sleep=time.sleep):
    if mode == "single":
        sleep(max(0,due-clock())/NS)
        return 1
    if mode != "staged":
        raise ValueError(mode)
    count = 0
    for lead in (6000000,1500000,350000,0):
        delta = due-clock()-lead
        if delta > 0:
            sleep(delta/NS)
            count += 1
    return count


def statistics(run, mode, hz, rows, cpu):
    n = len(rows)
    def pct(v,p):
        return sorted(v)[(n*p-1)//100]
    late,ready,sleeps = zip(*rows)
    longest = streak = 0
    for t in ready:
        streak = streak+1 if t>1000000 else 0
        longest = max(longest,streak)
    return (run,mode,hz,n,sum(sleeps),cpu,
            sum(t<=250000 for t in late),sum(t<=1000000 for t in late),
            sum(t<=1000000 for t in ready),pct(late,50),pct(late,95),max(late),
            pct(ready,95),pct([r-l for r,l in zip(ready,late)],95),longest)


def trace(run, mode):
    samples = fixture["samples"]("mac")
    schedule = fixture["schedule"]()
    encode = fixture["encode"]
    key = bytes(range(32))  # public test vector, never used outside this process
    clock = time.perf_counter_ns
    encode(key,b"M",b"D",0,samples[0])
    rows = []
    cpu = []
    start = clock()+NS//2
    for hz,lo,hi in SEGMENTS:
        before = time.thread_time_ns()
        for i in range(lo,hi):
            due = start+schedule[i]
            sleeps = wait(due,mode)
            call = clock()
            packet = encode(key,b"M",b"D",i,samples[i%3])
            done = clock()
            if len(packet) != 448:
                raise ValueError("fixture changed")
            rows.append((call-due,done-due,sleeps))
        cpu.append(time.thread_time_ns()-before)
    for (hz,lo,hi),used in zip(SEGMENTS,cpu):
        yield statistics(run,mode,hz,rows[lo:hi],used)


if __name__ == "__main__":
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(FIELDS)
    for run,mode in enumerate(ORDER,1):
        out.writerows(trace(run,mode))
        sys.stdout.flush()
