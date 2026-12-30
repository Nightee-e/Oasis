"""Offline exchanges for the six equal-price calendars. No extra network slots."""
import csv
from itertools import accumulate
from pathlib import Path
from runpy import run_path
import sys

HERE = Path(__file__).resolve().parent
s = run_path(str(HERE.parent/"research/visibility/shared_schedule.py"))
peak = run_path(str(HERE/"rotated_peak.py"))
K,T,N,EMPTY,check = (s[key] for key in ("K","T","N","EMPTY","check"))


def intervals(phase,slots,delay):
    # Consecutive ordinal positions, still unrolled at the one-second seam.
    prefix = [0,*accumulate(slots*2)]
    windows = []
    for i,lag in enumerate(delay):
        t = i//K*100+phase[i%K]
        windows.append(range(prefix[t+lag],prefix[t+63]))
    return windows


def bound(windows,groups):
    """Upper bound on total receipts for this subset, even without competing traffic."""
    total = 0
    for start in range(0,N,K):
        choices = [windows[start+g] for g in groups if windows[start+g]]
        total += min(len(choices),len(set().union(*choices)))
    return total


def certificate(gate,kind,phase,windows,total):
    if kind == "aligned":
        check(total<N,"expected at least one miss")
        return total//K,1
    cohort = range(448,468,2)
    possible = set().union(*(windows[j*K+g] for g in cohort for j in (10,11)))
    check(len(possible)<len(cohort),"no forced consecutive misses")
    if kind == "rotated":
        group = [56]
    else:
        first = 8 if gate=="original" else 7
        group = [g for g,p in enumerate(phase) if first<=p<=24]
    return bound(windows,group)//len(group),2


def adjacent(ok,i):
    # Two consecutive misses on either side are enough to reject a removal.
    left,right = (i-K)%N,(i+K)%N
    return ((0 if ok[left] else 1+(not ok[left-K]))
            + (0 if ok[right] else 1+(not ok[(right+K)%N])))


def exchange(plan,windows,limit,floor,variant):
    ok = bytearray(N)
    for i in plan:
        if i>=0:
            ok[i] = 1
    count = [sum(ok[g::K]) for g in range(K)]

    def take(i,pos):
        j = plan[pos]
        plan[pos] = i
        ok[i],ok[j] = 1,0
        count[i%K] += 1
        count[j%K] -= 1

    def donors(i,visited):
        for pos in windows[i]:
            pos %= N
            j = plan[pos]
            check(j>=0,"reachable idle slot")
            h = j%K
            if h not in visited:
                risk = adjacent(ok,j)
                if risk<limit:
                    yield h,risk,pos

    # First break long runs. Direct balancing passes then strictly decrease
    # the sum of squared counts by moving from H to G only if H >= G+2.
    repair = True
    while True:
        todo = [i for i,x in enumerate(ok) if not x and windows[i]]
        todo.sort(key=lambda i:(count[i%K],-len(windows[i])))
        changed = False
        for i in todo:
            if repair and adjacent(ok,i)<limit:
                continue
            best = min(((-count[h],risk,p) for h,risk,p in donors(i,())
                        if repair or count[h]>count[i%K]+1),default=None)
            if best is not None:
                take(i,best[2])
                changed = True
        if min(count)>=floor:
            return
        if variant=="path":
            break
        check(repair or changed,"no further direct improvement")
        repair = False

    # Each intermediate group gives up one safe position and gains another
    # generation. Apply from the surplus end. No group occurs twice.
    def fill(root):
        previous = {root:None}
        queue = [root]
        for g in queue:
            missing = [i for i in range(g,N,K) if not ok[i] and windows[i]]
            missing.sort(key=lambda i:-len(windows[i]))
            for i in missing:
                for h,_,p in donors(i,previous):
                    previous[h] = i,p
                    if count[h]>floor:
                        while h!=root:
                            item,pos = previous[h]
                            take(item,pos)
                            h = item%K
                        return
                    queue.append(h)
        raise ValueError("no balancing path")

    for g in sorted(range(K),key=count.__getitem__):
        while count[g]<floor:
            fill(g)


def build(root,out,variant):
    phase,slots = ((root/name).read_bytes() for name in ("phases.bin","slots.bin"))
    out.mkdir()
    (out/"phases.bin").write_bytes(phase)
    (out/"slots.bin").write_bytes(slots)
    with (root/"shared-cuts.csv").open(encoding="ascii") as f:
        cuts = list(csv.DictReader(f))
    with (out/"shared-schedule.csv").open("x",encoding="ascii",newline="") as f:
        writer = csv.writer(f,lineterminator="\n")
        writer.writerow(s["FIELDS"][:-1]+["changed","more","less","same","gained","lost","shortfall","net"])
        for gate in ("original","early"):
            for kind in ("aligned","rotated","uniform"):
                name = f"{gate}-{kind}"
                delay = (root/f"{name}-bounds.bin").read_bytes()
                data = (root/f"{name}.bin").read_bytes()
                before = s["verify"](data,phase,slots,delay)
                rows = [[int(row[k]) for k in s["CUTS"][2:]] for row in cuts
                        if (row["input"],row["bound"])==(gate,kind)]
                miss = s["p"]["verify_cuts"](phase,slots,delay,0,rows)
                check(miss==before.count(0),"baseline total")
                windows = intervals(phase,slots,delay)
                floor,limit = certificate(gate,kind,phase,windows,N-miss)
                plan = []
                for t,n in enumerate(slots):
                    for _ in range(n):
                        g = s["at"](data,len(plan))
                        plan.append(-1 if g==EMPTY else (t-phase[g])//100%90*K+g)
                if variant=="peak" and kind=="rotated":
                    packed = peak["make"](gate,phase,slots,delay,rows,plan,windows,before,floor)
                else:
                    exchange(plan,windows,limit,floor,variant)
                    packed = s["pack"]([i%K if i>=0 else EMPTY for i in plan])
                after = s["verify"](packed,phase,slots,delay)
                stats = s["audit"](after)
                check(stats[:4]==[N-miss,miss,floor,limit],"bounds not attained")
                diff = [before[g::K].count(0)-after[g::K].count(0) for g in range(K)]
                gained = sum(not a and b!=0 for a,b in zip(before,after))
                lost = sum(not b and a!=0 for a,b in zip(before,after))
                changed = sum(s["at"](data,i)!=s["at"](packed,i) for i in range(N))
                # A displaced job can regain a different position in a later pass.
                check(sum(diff)==0 and gained==lost and gained<=changed,"receipt accounting")
                shortfall = sum(max(0,floor-90+before[g::K].count(0)) for g in range(K))
                net = sum(x for x in diff if x>0)
                check(shortfall<=net<=gained,"transfer accounting")
                writer.writerow([gate,kind,max(delay),N,*stats,changed,sum(d>0 for d in diff),
                                 sum(d<0 for d in diff),diff.count(0),gained,lost,shortfall,net])
                (out/f"{name}-bounds.bin").write_bytes(delay)
                (out/f"{name}.bin").write_bytes(packed)


def mask_rows(folder,variants):
    cols = []
    names = ["group"]
    for gate in ("original","early"):
        for variant in variants:
            names.append(gate+"_"+variant)
            prefix = folder/variant
            name = gate+"-rotated"
            a = s["verify"]((prefix/(name+".bin")).read_bytes(),
                            (prefix/"phases.bin").read_bytes(),(prefix/"slots.bin").read_bytes(),
                            (prefix/(name+"-bounds.bin")).read_bytes())
            cols.append(a)
    yield names
    for g in range(K):
        yield [g,*(format(sum(1<<j for j,x in enumerate(a[g::K]) if x),"023x") for a in cols)]


def main(root,out):
    out.mkdir()
    # The peak comparison changes only the two rotated cases of the direct run.
    for variant in ("direct","path","peak"):
        build(root,out/variant,variant)
    for name,variants in (("rotated",("direct","path")),("peak",("peak",))):
        with (out/f"win-{name}.csv").open("x",encoding="ascii",newline="") as f:
            csv.writer(f,lineterminator="\n").writerows(mask_rows(out,variants))


if __name__=="__main__":
    main(*map(Path,sys.argv[1:]))
