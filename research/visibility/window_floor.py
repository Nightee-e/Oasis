"""Keep the 90 Hz low-peak arrival pattern. Maximize the minimum service in 63 ticks."""
from collections import deque
from itertools import accumulate
from pathlib import Path
from runpy import run_path
import csv
import sys

HERE = Path(__file__).resolve().parent
low = run_path(str(HERE/"low_peak.py"))
a = low["a"]
check = a["check"]
HZ,SIZE,K = 90,596,1250
P,B,W = HZ*100,13888,63


def old():
    r, = (x for x in low["records"]() if x[0]==HZ)
    check(r[:4]==(HZ,SIZE,K,0),"baseline")
    return r


def stored():
    slots = list(bytes.fromhex((HERE/"window-90.hex").read_text(encoding="ascii")))
    return (*old()[:5],slots)


def upper():
    arrival = old()[4]
    h,tails,_ = a["m"]["streams"](HZ)
    i,j = 4338,4869
    public = sum(h[i:j])+sum(320*n for r,d,n in tails[0] if i<=r and r+d<=j)
    quota = ((j-i)*B-public)//SIZE
    must = sum(arrival[t%100] for t in range(i+W,j-W+1))
    return public,quota,must,quota-must


def build(minimum):
    # Cumulative count X(t) at the start of tick t. No job may be served
    # before its release. Every job is due at the end of its 63rd tick.
    arrival = old()[4]
    prefix = list(accumulate(arrival,initial=0))
    def y(t):
        return K*(t//100)+prefix[t%100]
    high,tails,_ = a["m"]["streams"](HZ)
    graph = [[] for _ in range(P)]
    def edge(i,j,c):
        graph[i].append((j%P,c-(j//P)*HZ*K))
    for i in range(P):
        edge(i,i-1,0)
        edge(i,i-W,-minimum)
        edge(i,i+1,(B-high[i]-319)//SIZE)
    for _,i,n,need in a["elastic"]["pressure"]((high,tails)):
        # Search margin only. verify() accounts for actual carries and checks every block.
        cap = (n*B-need-320)//SIZE
        if cap<y(i+n)-y(i-W+1):
            edge(i,i+n,cap)
    x = [y(i) for i in range(P)]
    pending = [True]*P
    q = deque(range(P))
    while q:
        i = q.popleft()
        pending[i] = False
        for j,c in graph[i]:
            if x[j]>x[i]+c:
                x[j] = x[i]+c
                check(x[j]>=y(j-W+1),"deadline")
                if not pending[j]:
                    q.append(j)
                    pending[j] = True
    nums = [b-a for a,b in zip(x,x[1:]+[x[0]+K*HZ])]
    check(x[0]==0 and min(nums)>=0,"seam")
    row = HZ,SIZE,K,x[0],arrival,nums
    a["verify"](*row)
    return row


def windows(row):
    slots = row[5]*2
    return [sum(slots[t:t+W]) for t in range(P)]


def replay(root):
    p = run_path(str(HERE/"peak_replay.py"))
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(["source","fast","trial","plan","received","ready_1ms","fixed",
                  "worst","streak","max_ns","last_finish_ns"])
    for series in ("low","fields"):
        folder = root/series
        for r in p["f"]["rows"](folder/"summary.csv"):
            if r["hz"]!=HZ or r["adaptive"]!=2:
                continue
            fast = r.get("fast",-1)
            directory = folder if fast==-1 else folder/str(fast)
            for plan in (2,3):
                row = dict(zip(p["FIELDS"],p["replay"](directory,r,service=plan)))
                out.writerow([series,fast,r["trial"],plan,
                              *[row[k] for k in ("received","ready_1ms","fixed","worst",
                                                  "streak","max_ns","last_finish_ns")]])


def controls():
    w = run_path(str(HERE/"wire_pressure.py"))
    data = w["traces"](w["ROOT"],"ninety",90,1000000,True)
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(w["FIELDS"])
    for plan in (2,3):
        for side in (0,1):
            for method,trial in [("sync",i) for i in range(4)]+[("mixed",-1)]:
                r = w["scenario"]([x[side] for x in data],90,plan,method,trial)
                out.writerow(["ninety",1,plan,side,method,trial,*r])


if __name__=="__main__":
    if sys.argv[1:]==["--generate"]:
        print(bytes(build(upper()[-1])[5]).hex())
    elif sys.argv[1:]==["--controls"]:
        controls()
    elif sys.argv[1:]==["--fees"]:
        w = run_path(str(HERE/"wire_pressure.py"))
        w["sweep"](w["ROOT"],plan=3)
    elif len(sys.argv)==2:
        replay(Path(sys.argv[1]))
    else:
        print("public, quota, mandatory, upper",upper())
        for row in (old(),stored()):
            values = windows(row)
            print("checks",a["verify"](*row),"floor",min(values),"three windows",
                  [values[t%P] for t in (476,9476,14157)])
        check(min(windows(stored()))==upper()[-1],"attainment")
