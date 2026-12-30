"""Balanced four-way crossover. Each invocation of the Rust program is a new process."""
import subprocess
from pathlib import Path
from time import monotonic_ns
import sys


def design():
    cases = [(60,102),(60,50),(90,102),(90,50)]
    for i in range(4):
        for j in (0,1,3,2):
            yield i,*cases[(i+j)%4]


def run(exe,folder):
    import resource
    def cpu():
        t = resource.getrusage(resource.RUSAGE_CHILDREN)
        return t.ru_utime+t.ru_stime
    folder.mkdir()
    with (folder/"summary.csv").open("x",encoding="ascii") as out:
        print("trial,hz,width,failed,bad,duplicate,elapsed_ns,cpu_ns",file=out)
        for i,hz,b in design():
            target = folder/f"{i}-{hz}-{b}.bin"
            start,c = monotonic_ns(),cpu()
            result = subprocess.run([exe,str(hz),str(b),target],capture_output=True,check=True,text=True)
            elapsed,used = monotonic_ns()-start,round((cpu()-c)*1e9)
            print(i,result.stdout.strip(),elapsed,used,sep=",",file=out,flush=True)


if __name__=="__main__":
    run(sys.argv[1],Path(sys.argv[2]))
