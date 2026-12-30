"""Independent witnesses for source-only upper bounds and simultaneous schedules."""
from collections import deque
from itertools import accumulate
from pathlib import Path
from runpy import run_path
from struct import iter_unpack
from shutil import copyfile
import csv
import subprocess
import sys

HERE = Path(__file__).resolve().parent
WIN = HERE.parents[1]/"analysis"
J = run_path(str(HERE/"joint_input.py"))
check = J["check"]
K,T,N = 1250,9000,112500
CUTS = "input source start length forced slots miss".split()


def conflict(phase,slots):
    # source, destination, nominal release, eligibility lag, count
    jobs = [("B","C",2031,62,20),("A","C",2032,61,18),("A","D",2033,61,18)]
    windows = []
    for i,(_,_,r,lag,n) in enumerate(jobs):
        check(phase.count(r%100)>=n,"cohort")
        windows.append([t for t in range(r+lag,r+63) if slots[t]])
    check(windows==[[2093],[2093,2094],[2094]],"windows")
    m,n = slots[2093:2095]
    check((m,n)==(20,18),"capacity")
    # If x copies of AC use the first gate and y the second, enumerate
    # every possible split, then fill remaining capacity with BC and AD.
    best=max(x+y+min(20,m-x)+min(18,n-y)
             for x in range(19) for y in range(19-x))
    check(best==m+n==38,"two-port cover")
    return sum(row[-1] for row in jobs),best


def read_trace(path,phase,slots,lags,extra,direction):
    raw = path.read_bytes()
    check(len(raw)==8*N,"trace size")
    data = iter_unpack("<4H",raw)
    ages = [bytearray(N) for _ in range(4)]
    for t,capacity in enumerate(slots):
        for _ in range(capacity):
            busy = set()
            for source,g in enumerate(next(data)):
                if g==65535:
                    continue
                check(g<K,"group")
                if direction:
                    sink = (source+direction*g)%4
                    check(sink not in busy,"receiver collision")
                    busy.add(sink)
                wait = (t-phase[g])%100
                index = ((t-wait)//100%90)*K+g
                check(lags[source][index]+extra<=wait<=62,"outside window")
                check(not ages[source][index],"duplicate")
                ages[source][index] = 10+wait
    check(next(data,None) is None,"extra opportunities")
    return ages


def cuts(phase,slots,lag,extra,ages):
    """Close a set of slots under the eligibility windows of assignments it contains."""
    work=deque()
    assigned=[[] for _ in slots]
    lo,hi=[],[]
    for i,age in enumerate(ages):
        r=i//K*100+phase[i%K]
        lo.append(r+lag[i]+extra)
        hi.append(r+63)
        check(lo[-1]<hi[-1],"ineligible")
        if age:
            assigned[(r+age-10)%T].append(i)
        else:
            work.append(i)
    covered=bytearray(T)
    while work:
        i=work.popleft()
        for t in range(lo[i],hi[i]):
            w=t%T
            if not covered[w]:
                covered[w]=1
                check(len(assigned[w])==slots[w],"unfilled reachable opportunity")
                work.extend(assigned[w])
    check(0 in covered,"expected a free boundary")
    # Rotate away the seam, then count all forced demands again, including
    # the missed ones. No reliance on which assignments generated the cuts.
    origin=covered.index(0)
    label=[-1]*T
    rows=[]
    for j in range(T):
        w=(origin+j)%T
        if covered[w]:
            if not covered[w-1]:
                rows.append([w,0,0,0])
            label[w]=len(rows)-1
            rows[-1][1]+=1
            rows[-1][3]+=slots[w]
    for a,b in zip(lo,hi):
        k=label[a%T]
        if k>=0 and (a-rows[k][0])%T+(b-a)<=rows[k][1]:
            rows[k][2]+=1
    check(sum(m-n for _,_,m,n in rows)==ages.count(0),"dual gap")
    return [[i,l,m,n,m-n] for i,l,m,n in rows]


def verify_cuts(phase,slots,lag,extra,rows):
    """The upper bound needs just the input and disjoint intervals, no schedule."""
    used=bytearray(T)
    for k,(i,length,forced,capacity,miss) in enumerate(rows,1):
        check(0<=i<T and 0<length<=T and miss==forced-capacity>0,"cut")
        total=0
        for t in range(i,i+length):
            check(not used[t%T],"overlapping cuts")
            used[t%T]=k
            total+=slots[t%T]
        check(total==capacity,"wrong capacity")
    prefix=[0,*accumulate(int(v!=0) for v in used+used)]
    counted=[0]*len(rows)
    for j,delta in enumerate(lag):
        r=j//K*100+phase[j%K]
        a,b=r+delta+extra,r+63
        check(a<b,"gate already closed")
        if prefix[b]-prefix[a]==b-a:
            check(used[a%T]==used[(b-1)%T],"merged cut")
            counted[used[a%T]-1]+=1
    check([r[2] for r in rows]==counted,"incorrect forced set")
    return sum(counted)-sum(r[3] for r in rows)


def summary(ages):
    count=stale=gap=peak=empty=run=0
    worst=90
    for row in ages:
        for g in range(K):
            valid=[(k,v) for k,v in enumerate(row[g::K]) if v]
            count+=len(valid)
            worst=min(worst,len(valid))
            if not valid:
                empty+=1
                stale+=T
                run=90
                continue
            prev,age=valid[-1]
            prev-=90
            for k,v in valid:
                end=(k-prev)*100+v
                peak=max(peak,end)
                gap=max(gap,end-age)
                stale+=max(0,end-270)
                run=max(run,k-prev-1)
                prev,age=k,v
    return [count,4*N-count,worst,run,empty,stale,peak,gap]


def prepare(folder):
    base=folder/"input"
    run_path(str(WIN/"dispatch_inputs.py"))["main"](base)
    early=folder/"early"
    early.mkdir()
    copyfile(base/"port.txt",early/"port.txt")
    for k in range(4):
        copyfile(base/f"early-{k}.bin",early/f"lag-1-{k}.bin")
    return [("original",base,0),("defer",base,1),("early",early,0)]


def rebuild(exe,folder):
    folder.mkdir()
    inputs=prepare(folder)
    _,slots,phase,_=J["pattern"](90,3)
    conflict(phase,slots)
    with (folder/"destination-cuts.csv").open("x",encoding="ascii",newline="") as cf, \
         (folder/"destination-results.csv").open("x",encoding="ascii",newline="") as rf:
        c=csv.writer(cf,lineterminator="\n")
        w=csv.writer(rf,lineterminator="\n")
        c.writerow(CUTS)
        for label,source,extra in inputs:
            lags=[(source/f"lag-1-{k}.bin").read_bytes() for k in range(4)]
            path=folder/f"case-{label}"
            output=subprocess.check_output([exe,source,path,str(extra)],text=True)
            reader=csv.DictReader(output.splitlines())
            if label=="original":
                w.writerow(["input",*reader.fieldnames[1:]])
            metrics={}
            for row in reader:
                w.writerow([label,*list(row.values())[1:]])
                k=row["direction"],row["method"],int(row["parameter"])
                check(k not in metrics and int(row["extra"])==extra,"case")
                metrics[k]=[int(row[m]) for m in "done miss worst run empty stale peak gap".split()]
            reference=read_trace(path/"plus-source.bin",phase,slots,lags,extra,0)
            check(summary(reference)==metrics["plus","source",1],"source")
            bound=0
            for s in range(4):
                rows=cuts(phase,slots,lags[s],extra,reference[s])
                bound+=verify_cuts(phase,slots,lags[s],extra,rows)
                c.writerows([label,s,*r] for r in rows)
            for sign,name in [(1,"plus"),(-1,"minus")]:
                for text,limit in [("capped",12),("explore",13)]:
                    result=read_trace(path/f"{name}-{text}.bin",phase,slots,lags,extra,sign)
                    stats=summary(result)
                    check(stats==metrics[name,"capped",limit],"schedule")
                    check(stats[1]>=bound,"upper bound violated")
                    if label=="original" or limit==13:
                        check(stats[1]==bound,"gap")
            print(label,"minimum misses per direction",bound)


if __name__=="__main__":
    if len(sys.argv)!=3:
        raise SystemExit("destination_check.py EXE NEW_DIRECTORY")
    rebuild(Path(sys.argv[1]).resolve(),Path(sys.argv[2]))
