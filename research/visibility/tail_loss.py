"""Exact cyclic outage under a rolling budget of additional lost appointments."""
from pathlib import Path
from runpy import run_path
import csv
import sys

HERE = Path(__file__).resolve().parent
m = run_path(str(HERE/"tail_check.py"))
K,N,B,FEE,PHASE,check = (m[k] for k in ("K","N","B","FEE","PHASE","check"))
s = m["s"]
FIELDS = ("gate us lost floor groups_below79 run witness_group previous next "
          "peak_bytes gap_bytes deadline_peak_bytes").split()


def horizon(active,h):
    """Each entry is (generation in 0..89, charge completion age)."""
    check(0<=h<len(active),"loss budget")
    peak = gap = 0
    worst = (-1,-1,-1)
    for i,(j,end) in enumerate(active):
        k,start = active[i-h-1]
        delta = (j-k)%90 or 90
        worst = max(worst,(delta-1,k,j))
        peak = max(peak,delta*100*B+end)
        gap = max(gap,delta*100*B+end-start)
    return worst,peak,gap


def charged(path,gate,us):
    names = (gate+"-rotated","phases","slots",gate+"-rotated-bounds")
    raw,phase,counts,lag = [(path/(name+".bin")).read_bytes() for name in names]
    check(phase==PHASE,"phases")
    age = s["verify"](raw,phase,counts,lag)
    carry = list(map(int,(path/"carry.txt").read_text(encoding="ascii").split()))
    starts = m["clock"](counts,carry)
    active = [[] for _ in range(K)]
    tail = (us*9*B+999)//1000
    for i,x in enumerate(starts[:N]):
        g = s["at"](raw,i)
        if g==s["EMPTY"]:
            continue
        t = x//B
        nominal = t-(t-phase[g])%100
        j = nominal//100%90
        end = x+FEE-(nominal-9)*B
        check(age[j*K+g]==10+t-nominal and end+tail<=72*B,"deadline")
        active[g].append((j,end))
    return [sorted(row) for row in active],tail


def sweep(active,tail,budgets):
    counts = list(map(len,active))
    for h in budgets:
        worst = (-1,-1,-1,-1)
        peak = gap = 0
        for g,row in enumerate(active):
            (run,k,j),p,d = horizon(row,h)
            worst = max(worst,(run,g,k,j))
            peak = max(peak,p+tail)
            gap = max(gap,d+tail)
        yield [h,min(counts)-h,sum(n-h<79 for n in counts),*worst,
               peak,gap,((worst[0]+1)*100+72)*B]


def main(root):
    w = csv.writer(sys.stdout,lineterminator="\n")
    w.writerow(FIELDS)
    for us in (1000,500,100,50):
        for gate in ("early","original"):
            active,tail = charged(root/f"spread-{us}",gate,us)
            for row in sweep(active,tail,range(7)):
                w.writerow([gate,us,*row])


if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("tail_loss.py RESULT")
    main(Path(sys.argv[1]))
