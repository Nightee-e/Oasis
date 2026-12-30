"""Run the paired sleep control in separate local processes on macOS or Linux."""
from pathlib import Path
import resource
import sys
import time
import subprocess


def run(binary, dest):
    dest.mkdir()
    print("pair,short,elapsed_ns,cpu_ns",flush=True)
    for i in range(8):
        for short in [i%2,1-i%2]:
            path = dest/f"p{i}-{short}"
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
            start = time.monotonic_ns()
            with (dest/f"run{i}-{short}.csv").open("xb") as out:
                subprocess.run([str(binary),str(path),"short" if short else "whole"],
                               stdout=out,check=True)
            elapsed = time.monotonic_ns()-start
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            cpu = (after.ru_utime-before.ru_utime)+(after.ru_stime-before.ru_stime)
            print(i,short,elapsed,round(cpu*1e9),sep=",",flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
