"""Rebuild the directed paths from local trial receipts, export aggregates only."""
import csv
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from split_check import check, age
from stage_envelope import NS, window

A,B,C,S = 0,1,2,6
LINKS = [(S,A),(S,B),(A,B),(A,C),(B,C)]
TICK = 25_000_000
CUTS = [g*TICK for g in (80,88,96)]


def plan(via, g, exclusive=False):
    """Build the two routes independently of the Rust masks. Deduplicate local hops."""
    if g < 80 or g >= 96 or exclusive:
        paths = [(S,A if g < 80 else B,C)] * 2
    else:
        paths = [(S,A,C),(S,A,B,C) if via else (S,B,C)]
    return {(LINKS.index((u,v)),2*g+(lane if v==C else 0))
            for lane,path in enumerate(paths) for u,v in zip(path,path[1:])}


def policy(fault, e, sender, ns, cut=CUTS[1]):
    if fault=="Revoke" and sender==A and ns>=cut:
        return "denied"
    if A in LINKS[e] and ns>=CUTS[2] or ns>=161*TICK:
        return "denied"
    if ns>=cut and (fault=="Edge" and LINKS[e]==(A,C) or fault=="Down" and A in LINKS[e]):
        return "closed"
    return "queued"


def directions(r,d):
    ends = r["ends"]
    source, dest = (S,C) if d==0 else (C,S)
    change = r.get("change","Fixed")
    cut = r.get("cut_ns",CUTS[1])
    notice = r.get("observed",[0,0])[d]
    previous = None
    if change=="Rotate":
        tick = cut//TICK+4
        check(cut%TICK==0 and 84<=tick<=96 and tick*TICK<=notice<=r["generated"][tick][d],
              "rotation notification")
    if change.startswith("Notice"):
        tick = int(change.split("(")[1].split(",")[0])
        check(tick in (88,89,92) and tick*TICK<=notice<=r["generated"][tick][d],"notice clock")
    remote = change in ("Peer","Repair")
    if remote:
        check(CUTS[1]<=notice<CUTS[2],"remote close")
    attempts = {(e,i):(ns,kind) for e,side,i,ns,kind in r["attempts"] if side==d}
    check(len(attempts)==sum(side==d for _,side,_,_,_ in r["attempts"]), "duplicate dispatch")
    seen = {}
    ack = {}
    for e in range(5):
        for records, table in ((ends[2*e+1-d]["received"],seen), (ends[2*e+d]["acks"],ack)):
            for i,t in records:
                check((e,i) not in table,"duplicate link receipt")
                table[e,i] = t
    check(ack.keys() <= seen.keys() <= attempts.keys(), "orphan receipt")
    arrivals = defaultdict(list)
    for (e,i),at in seen.items():
        ns,kind = attempts[e,i]
        check(kind=="queued" and ns<=at<=ack.get((e,i),at), "hop order")
        arrivals[LINKS[e][1-d],i//2].append(at)
    counts = Counter()
    elapsed = []
    missing, late = [0]*4,[0]*4
    for g,pair in enumerate(r["generated"]):
        generated = pair[d]
        check(generated >= g*TICK, "source clock")
        arrivals[source,g] = [generated]
        hops = plan(r["via"],g,change=="Exclusive")
        if change=="Rotate" and 80<=g<96:
            # C still sends one copy to each side. Only the selected proxy
            # forwards it to S. No intermediate A-B hop in this trial.
            side = 1 if g>=tick else g%2
            hops = {(side,2*g),(3,2*g),(4,2*g+1)}
            if g+1==tick and side==0:
                ns,_ = attempts[1,2*g]
                check(notice<=ns<(g+2)*TICK,"rotation repair window")
                check(min(arrivals[B if d else S,g])<=notice,"uncached rotation")
                hops.add((1,2*g))
                previous = dict(generation=g,ready=True,replay=True,
                                timely=bool(arrivals[dest,g] and min(arrivals[dest,g])<=generated+2*TICK))
        elif notice and (80 if remote else 88)<=g<96:
            upstream = arrivals[B if d else S,g]
            direct = (1,2*g)
            backup = attempts.get(direct)
            if backup:
                check(backup[0]>=notice,"standby sent before notice")
            if remote:
                old = attempts.get((2 if d else 0,2*g))
                promoted = bool(backup and not old)
                if backup and old:
                    check(change=="Repair" and previous is None and backup[0]<(g+2)*TICK,
                          "expired or repeated repair")
                    check(upstream and min(upstream)<=notice, "uncached content")
                    check(not any((2 if d else 0,2*k) in attempts for k in range(g+1,96)),
                          "repaired an older generation")
                    hops.add(direct)
                    delivery = min(arrivals[dest,g],default=None)
                    previous = dict(generation=g,replay=True,ready=True,
                                    already_seen=delivery is not None and delivery<=notice,
                                    timely=delivery is not None and delivery<=generated+2*TICK)
                check(promoted or not upstream or min(upstream)<notice,"ignored remote close")
            else:
                promoted = g>=tick
                if g+1==tick:
                    ready = bool(upstream and min(upstream)<=notice)
                    sent = bool(backup)
                    if sent:
                        check(ready and "true" in change and backup[0]<(g+2)*TICK,"invalid repair")
                        hops.add(direct)
                    previous = dict(ready=ready, replay=sent,
                                    timely=bool(arrivals[dest,g] and min(arrivals[dest,g])<=generated+2*TICK))
            if promoted:
                hops -= {(0,2*g),(2,2*g)}
                hops.add(direct)
        for e,i in hops:
            sender = LINKS[e][d]
            upstream = arrivals[sender,g]
            if not upstream:
                counts["unfed"] += 1
                check((e,i) not in attempts, "forwarded without source data")
                continue
            check((e,i) in attempts, "missing dispatch decision")
            ns,kind = attempts.pop((e,i))
            check(ns>=min(upstream), "forwarded before upstream receipt")
            expected = policy(r["fault"],e,sender,ns,cut)
            # A one-sided close can leave a peer able to enqueue before it learns.
            check(kind==expected or remote and expected=="closed" and kind=="queued",
                  "grant or closure")
            counts[kind] += 1
        k = bisect_right(CUTS, g*TICK)
        if arrivals[dest,g]:
            first = min(arrivals[dest,g])
            elapsed.append(first-g*TICK)
            late[k] += int(first-generated>2*TICK)
        else:
            elapsed.append(None)
            missing[k] += 1
    check(len(elapsed)==160 and not attempts, "schedule coverage")
    counts["unseen"] = counts["queued"]-len(seen)
    counts["unacked"] = counts["queued"]-len(ack)
    # Missing interior generations never refresh the receiver. The suffix minimum
    # in age() skips them in favour of a later delivered update.
    peak = None
    if elapsed[0] is not None and elapsed[0] < TICK and elapsed[-1] is not None:
        peak = age([10**9 if t is None else (t+999)//1000 for t in elapsed])
    data = dict(hops=counts, missing=missing, late=late, age_us=peak)
    if notice:
        data.update(notice_us=(notice-cut+999)//1000,previous=previous)
    if change=="Rotate":
        data["gaps"] = [i for i,t in enumerate(elapsed) if t is None]
    return data


def slots():
    with (HERE.parent/"research/visibility/clock-link/slots.csv").open(encoding="ascii") as f:
        times = [int(s["start_ns"]) for s in csv.DictReader(f) if s["hz"]=="35"]
    return [bisect_right(CUTS, n*NS+t) for n in range(4) for t in times]


def summary(r):
    check(len(r["ends"])==18 and r["fault"] in ("None","Down","Edge","Revoke"),"trial")
    stage = [directions(r,i) for i in (0,1)]
    parts = slots()
    poses = []
    for i in range(8):
        dest = r["ends"][10+(i^1)]["received_us"]
        acks = r["ends"][10+i]["ack_us"]
        missed = [0]*4
        for k,t,a in zip(parts,dest,acks,strict=True):
            check(a is None or t is not None and 0<=t<=a, "pose receipt")
            missed[k] += int(t is None or t>8000)
        poses.append(missed)
    wire = []
    for h in (S,A,B,C):
        sent = []
        costs,wait = [0]*4,[0]*4
        for host,t,u,n in r["costs"]:
            if host==h:
                check(0<=t<=u and 28<n<=2048,"egress")
                sent.append((u,n))
                costs[bisect_right(CUTS,u)] += n
                k = bisect_right(CUTS,t)
                wait[k] = max(wait[k],(u-t+999)//1000)
        wire.append(dict(sent_B=costs, wait_us=wait, sent400_B=window(sorted(sent),400_000_000)))
    data = dict(via=r["via"],fault=r["fault"],kib=[r["kib"][h] for h in (S,A,B,C)],
                stage=stage,pose_late=poses,wire=wire)
    if r.get("change","Fixed")!="Fixed":
        data["change"] = r["change"]
    if data.get("change")=="Rotate":
        del data["via"]
        data["outage"] = r["cut_ns"]//TICK
    return data


if __name__=="__main__":
    for line in sys.stdin:
        if line.lstrip().startswith("source "):
            print(json.dumps(summary(json.loads(line.lstrip()[7:])),separators=(",",":")))
