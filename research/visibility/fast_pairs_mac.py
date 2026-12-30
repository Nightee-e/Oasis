"""Run the Win fast-pair design in fresh processes on a POSIX host."""
from pathlib import Path
from runpy import run_path
import subprocess
import sys
from time import monotonic_ns

HERE = Path(__file__).resolve().parent
WIN = run_path(str(HERE.parents[1]/"analysis"/"joint_windows.py"))


def run(exe,folder):
    import resource
    def cpu():
        t = resource.getrusage(resource.RUSAGE_CHILDREN)
        return t.ru_utime+t.ru_stime
    folder.mkdir()
    for lane in ("1","2"):
        (folder/lane).mkdir()
    with (folder/"summary.csv").open("x",encoding="ascii") as out:
        print("trial,lanes,adaptive,hz,width,failed,bad,duplicate,elapsed_ns,cpu_ns",file=out)
        for trial,hz,width in WIN["p"]["f"]["design"]():
            lanes = 1 if width==102 else 2
            target = folder/str(lanes)/f"{trial}-{hz}-2.bin"
            args = [exe,str(hz),"50",target,"low","fast"]
            if lanes==2:
                args.append("dual")
            start,c = monotonic_ns(),cpu()
            result = subprocess.run(args,capture_output=True,text=True,check=True)
            elapsed,used = monotonic_ns()-start,round((cpu()-c)*1e9)
            line = result.stdout.strip()
            WIN["check"](line.startswith(f"{hz},50,") and len(line.split(","))==5,"frame output")
            print(trial,lanes,2,line,elapsed,used,sep=",",file=out,flush=True)
    WIN["capture"](folder)


if __name__=="__main__":
    if len(sys.argv)!=3:
        raise SystemExit("fast_pairs_mac.py FRAME_UDP NEW_DIRECTORY")
    run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]))
