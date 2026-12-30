"""Generate and certify 16 offline calendars. Times are integral byte times."""
from pathlib import Path
from runpy import run_path
from shutil import copyfile
from struct import unpack
from tempfile import TemporaryDirectory
from itertools import accumulate
import csv
import subprocess
import sys

HERE = Path(__file__).resolve().parent
slots = run_path(str(HERE/"tail_slots.py"))
floor = run_path(str(HERE/"floor_check.py"))
win = run_path(str(HERE.parents[1]/"analysis/clock_margin.py"))
K,N,T,B,FEE,PHASE,check = (slots[k] for k in ("K","N","P","B","FEE","PHASE","check"))
s = floor["core"]
FIELDS = ("service gate us total minimum run lower peak_bytes gap_bytes "
          "total_forced total_positions groups group_forced group_positions width exchanges").split()


def clock(counts,carry):
    check(len(counts)==len(carry)==T and sum(counts)==N,"clock")
    starts = [t*B+carry[t]+k*FEE for t,n in enumerate(counts) for k in range(n)]
    check(all(a+FEE<=b for a,b in zip(starts,starts[1:]+[T*B])),"charge overlap")
    return starts+[x+T*B for x in starts]


def intervals(starts,lag,tail):
    result = []
    for i,d in enumerate(lag):
        t = i//K*100+PHASE[i%K]
        result.append(win["window"](starts,(t+d)*B,(t+63)*B-tail,FEE))
    return result


def bound(windows,mask):
    check(len(mask)==K+N and max(mask)==1 and sum(mask[:K])>0,"cut bits")
    size = sum(mask[:K])
    space = sum(mask[K:])
    prefix = list(accumulate(mask[K:]*2,initial=0))
    forced = sum(prefix[b]-prefix[a]==b-a for i,(a,b) in enumerate(windows) if mask[i%K])
    return size,forced,space,90+(space-forced)//size


def unavoidable(windows):
    worst = 1
    for g in range(K):
        streak = 0
        for a,b in windows[g::K]*2:
            streak = streak+1 if a==b else 0
            worst = max(worst,streak)
    # The original gate can have 10 groups competing for only eight
    # positions across the pair of generations 10 and 11.
    people = range(448,468,2)
    available = {k%N for g in people for j in (10,11)
                 for k in range(*windows[j*K+g])}
    return max(worst,2 if len(available)<len(people) else 1)


def verify(raw,counts,starts,lag,tail,windows):
    age = s["verify"](raw,PHASE,counts,lag)
    total,_,minimum,run,empty,*_ = s["audit"](age)
    check(0<total<N and empty==0,"coverage")
    plan = [-1]*N
    done = [0]*N
    for h,start in enumerate(starts[:N]):
        g = s["at"](raw,h)
        if g==s["EMPTY"]:
            continue
        t = start//B
        nominal = t-(t-PHASE[g])%100
        i = nominal//100%90*K+g
        elapsed = start-nominal*B
        check(elapsed>=lag[i]*B and elapsed+FEE+tail<=63*B,"timing")
        check(not done[i],"duplicate")
        done[i] = 9*B+elapsed+FEE
        plan[h] = i
    # Independently rebuild the total upper bound from the final matching.
    optimum,forced,capacity = win["certify"](windows,plan)
    check(total==optimum==N-forced+capacity,"total")
    peak = gap = 0
    for g in range(K):
        active = [(j,x) for j,x in enumerate(done[g::K]) if x]
        prev,last = active[-1]
        prev -= 90
        for j,x in active:
            # Worst case with the current tail at the budget and previous at zero.
            end = (j-prev)*100*B+x+tail
            peak = max(peak,end)
            gap = max(gap,end-last)
            prev,last = j,x
    return total,minimum,run,peak,gap,forced,capacity


def build(src,flow,out,service,us,gate):
    name = f"{gate}-{us}"
    dest = out/f"{service}-{us}"
    dest.mkdir(exist_ok=True)
    prefix = gate+"-rotated"
    for file in ("slots.bin","phases.bin","carry.txt",prefix+"-bounds.bin"):
        copyfile(src/file,dest/file)
    counts = (dest/"slots.bin").read_bytes()
    check((dest/"phases.bin").read_bytes()==PHASE,"sample phases")
    carry = list(map(int,(dest/"carry.txt").read_text(encoding="ascii").split()))
    lag = (dest/(prefix+"-bounds.bin")).read_bytes()
    tail = (B*9*us+999)//1000
    starts = clock(counts,carry)
    windows = intervals(starts,lag,tail)
    mask = (flow/(name+"-cut.bin")).read_bytes()
    groups,forced,capacity,minimum = bound(windows,mask)
    lower = unavoidable(windows)
    width = max(int(p.stem.split("-")[-1]) for p in flow.glob(name+"-*.u16"))
    plan = unpack(f"<{N}H",(flow/f"{name}-{width}.u16").read_bytes())
    plan,changes = floor["improve"](plan,PHASE,counts,lag,minimum,lower,windows)
    table = dest/(prefix+".bin")
    table.write_bytes(s["pack"](plan))
    total,worst,run,peak,gap,f,c = verify(table.read_bytes(),counts,starts,lag,tail,windows)
    check(worst==minimum and run>=lower,"cut")
    if service=="spread":
        check(run==lower,"unclosed streak")
    return ([service,gate,us,total,worst,run,lower,peak,gap,f,c,groups,forced,capacity,width,changes],
            [service,gate,us,floor["ranges"](mask[:K]),floor["ranges"](mask[K:])])


def main(plans,exe,out):
    out.mkdir()
    with TemporaryDirectory() as tmp, \
         (out/"tail-service.csv").open("x",encoding="ascii",newline="") as f, \
         (out/"tail-cuts.csv").open("x",encoding="ascii",newline="") as z:
        root = Path(tmp)
        slots["create"](plans,root/"services")
        details = csv.writer(f,lineterminator="\n")
        cuts = csv.writer(z,lineterminator="\n")
        details.writerow(FIELDS)
        cuts.writerow(["service","gate","us","groups","positions"])
        for name in ("old","spread"):
            src,flow = root/"services"/name,root/name
            subprocess.run([str(exe.resolve()),"--tail",str(src),str(src/"carry.txt"),str(flow)],check=True)
            for us in (1000,500,100,50):
                for gate in ("early","original"):
                    row,cut = build(src,flow,out,name,us,gate)
                    details.writerow(row)
                    cuts.writerow(cut)


if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("tail_check.py PLANS SHARED_FLOOR_EXECUTABLE NEW_DIRECTORY")
    main(*map(Path,sys.argv[1:]))
