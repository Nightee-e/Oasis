"""Audit public aggregates only. No network or session data required."""
from pathlib import Path
import json
import csv
import sys

ROOT = Path(__file__).resolve().parents[3]
ROLES = ("mac","win")
TARGET = {35:34,45:44,80:79}
RATES = (None,0,100,1000)


def check(ok,detail):
    if not ok:
        raise ValueError(detail)


def records(name):
    return [json.loads(s) for s in (ROOT/"analysis"/(name+".jsonl")).read_text(encoding="utf-8-sig").splitlines()]


def validate(row,was_shifted):
    n,hz = row["attempted"],row["hz"]
    check(n==8*hz and 0<=row["sent"]<=n and 0<=row["received"]<=n,"counts")
    if not row["feasible"]:
        check("sample8" not in row,"infeasible with results")
        return
    check(0<=row["ack"]<=row["sent"],"ack")
    keys = ["floor90","sample8","slot8","call1"]
    if was_shifted:
        keys.extend(("original8","original_floor90","encode8"))
        check(0<=row["ready1"]<=row["ready_slot"]<=n,"readiness")
    for k in keys:
        a,b = row[k]
        check(0<=a<=b<=(hz if k.endswith("90") else row["sent"]),k)
    for k,t in (("floor90","sample8"),("original_floor90","original8"))[:1+int(was_shifted)]:
        for f,count in zip(row[k],row[t]):
            check(count>=8*f and count<=7*hz+f,"sliding minimum")
    for earlier,later in (("sample8","slot8"),("original8","sample8"),
                          ("original_floor90","floor90"),("sample8","encode8")):
        if earlier in row and later in row:
            check(all(x<=y for x,y in zip(row[earlier],row[later])),(earlier,later))


def clocks():
    table = {}
    for num in (5,6,7,12,13):
        for role in ROLES:
            rows = records(f"clock-bounds-{num}-{role}")
            check(len(rows)==12,"clock rows")
            for i,row in enumerate(rows):
                rate,hz = RATES[i//3],(35,45,80)[i%3]
                check((row["role"],row["run"],row["ppm"],row["hz"])==(role,num,rate,hz),"identity")
                check(row["protocol"]==("quic" if num in (6,13) else "udp"),"protocol")
                check(row["eta_ns"]==(2000 if rate is not None else None),"eta")
                validate(row,num>=12)
                table[num,role,hz,rate] = row
    for (n,r,h,p),row in table.items():
        peer = table[n,ROLES[1-ROLES.index(r)],h,p]
        check(row["sent"]>=peer["received"]>=row.get("ack",0),"cross-peer")
        if n!=5:
            check(row["sent"]==peer["received"]==row["attempted"]==row.get("ack"),"incomplete clean run")
        if p is not None and row["feasible"]:
            other = table[n,r,h,{0:100,100:1000,1000:None}[p]]
            check(other["feasible"],"feasibility monotonicity")
            for key in ("floor90","sample8","slot8","call1","original_floor90","original8","encode8"):
                if key in row:
                    a,b = row[key]
                    c,d = other[key]
                    check(c<=a<=b<=d,("nested intervals",n,r,h,p,key))
    return table


def sumrange(rows,k):
    return [sum(r[k][i] for r in rows) for i in (0,1)]


def summary(table):
    yield ("run","role","ppm","attempted","received","ack","sample8_min","sample8_max",
           "earlier8_min","earlier8_max","floor35","floor45","floor80","ready_slot")
    for n in (5,6,7,12,13):
        for role in ROLES:
            for p in RATES:
                rows=[table[n,role,h,p] for h in TARGET]
                check(all(r["feasible"] for r in rows),"report requires feasible clocks")
                yield (n,role,p if p is not None else "causal",
                       *(sum(r[k] for r in rows) for k in ("attempted","received","ack")),
                       *sumrange(rows,"sample8"),
                       *(sumrange(rows,"original8") if n>=12 else ("","")),
                       *(f"{r['floor90'][0]}..{r['floor90'][1]}" for r in rows),
                       sum(r["ready_slot"] for r in rows) if n>=12 else "")


def shaped():
    data = records("lan-shaped-mac")+sum((records(f"shaped-{i}-win") for i in range(8,12)),[])
    tab={(r["run"],r["role"],r["segment"]):r for r in data}
    check(len(data)==len(tab)==32,"shape rows")
    for run in (8,9,10,11):
        for role in ROLES:
            for i in range(4):
                row=tab[run,role,i]
                peer=tab[run,ROLES[1-ROLES.index(role)],i]
                which=i if run<10 else 3-i
                cut=which>=2
                dual=which in (1,2)
                copies=(320-40*cut) if dual else (200-25*cut)
                check(row["mode"]==("D" if dual else "T") and row["cut"]==cut,"mode")
                check(row["kib"]==(56 if run in (8,11) else 28),"rate")
                check(row["attempted"]==row["accepted"]==copies+140,"shape attempts")
                check(row["pose_ack"]==peer["pose_seen"]==140 and row["stage_ack"]==peer["copies"]==copies,"receipt")
                check(row["unique"]==(145 if cut and not dual else 160),"distinct stages")
                check(0<=row["ack50"]<=peer["unique"] and 0<=row["pose_ack8"]<=140,"timing")
    return data


if __name__=="__main__":
    shaped()
    csv.writer(sys.stdout,lineterminator="\n").writerows(summary(clocks()))
