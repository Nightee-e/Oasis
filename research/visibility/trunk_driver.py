"""Three planned startup allowances in all six orders, same local UDP driver."""
from itertools import permutations
from pathlib import Path
import resource
import sys
import time
import subprocess


def run(binary,dest):
    dest.mkdir()
    print("trial,lag,elapsed_ns,cpu_ns",flush=True)
    for i,order in enumerate(permutations((3,12,14))):
        for lag in order:
            suffix = f"{i}-{lag}"
            before = resource.getrusage(resource.RUSAGE_CHILDREN)
            start = time.monotonic_ns()
            with (dest/f"run{suffix}.csv").open("xb") as out:
                subprocess.run([str(binary),str(dest/suffix),"short",str(lag)],stdout=out,check=True)
            elapsed = time.monotonic_ns()-start
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            cpu = (after.ru_utime-before.ru_utime)+(after.ru_stime-before.ru_stime)
            print(i,lag,elapsed,round(cpu*1e9),sep=",",flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]))
