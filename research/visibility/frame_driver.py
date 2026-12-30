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


def run(exe,folder,compare=False):
    import resource
    def cpu():
        t = resource.getrusage(resource.RUSAGE_CHILDREN)
        return t.ru_utime+t.ru_stime
    folder.mkdir()
    with (folder/"summary.csv").open("x",encoding="ascii") as out:
        prefix = "adaptive," if compare else ""
        print(prefix+"trial,hz,width,failed,bad,duplicate,elapsed_ns,cpu_ns",file=out)
        for i,hz,b in design():
            if compare:
                flag = int(b==50)+int(compare=="low")
                target = folder/f"{i}-{hz}-{flag}.bin"
                extra = [("adaptive" if flag==1 else "low")] if flag else []
                prefix = f"{flag},"
                b = 50
            else:
                target = folder/f"{i}-{hz}-{b}.bin"
                extra = []
            start,c = monotonic_ns(),cpu()
            result = subprocess.run([exe,str(hz),str(b),target,*extra],capture_output=True,check=True,text=True)
            elapsed,used = monotonic_ns()-start,round((cpu()-c)*1e9)
            print(prefix+str(i),result.stdout.strip(),elapsed,used,sep=",",file=out,flush=True)


if __name__=="__main__":
    if sys.argv[3:] not in ([],["adaptive"],["low"]):
        raise SystemExit("expected sender and new directory, optionally adaptive or low")
    run(sys.argv[1],Path(sys.argv[2]),sys.argv[3] if len(sys.argv)>3 else False)
