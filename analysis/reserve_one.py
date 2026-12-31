"""Share 35 immutable appointments between the 80/35 and 45 D64 calendars."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"research/visibility"))
from erasure_clock import build, impact
from phase_bridge import export, families
from uniform_clock import ACTION, BYTE, MS, verify, require


def make():
    aligned,phase = build(1)
    by_group = [{} for _ in phase]
    for row in aligned:
        t,k,g,n,size,at,due = row
        if k=="pose":
            by_group[g][at//100000000] = row
    # Each high slot offers 30 busy samples plus one from every ten free samples.
    offers = []
    for h in range(290):
        p = h%4
        free = []
        for c,(t,_,_,_,_,at,_) in by_group[h].items():
            recipients = []
            for g in range(290+(p-290)%4,1250,4):
                sample = at+9*(phase[g]-phase[h])
                if c not in by_group[g] and sample+MS<=t and t+ACTION*BYTE<=sample+7*MS:
                    recipients.append(g)
            entry = (len(recipients),t,h,c,recipients)
            if (100*c+16+25*p)%225<116:
                offers.append(entry)
            else:
                free.append(entry)
        require(len(free)==50,"free count")
        offers.extend(max(free[i:i+10]) for i in range(0,50,10))

    # Prefer scarce appointments, then the largest deficit and the existing block.
    center = families()
    for _,t,h,c,choices in sorted(offers):
        row = by_group[h].pop(c)
        candidates = [g for g in choices if len(by_group[g])<45 and c not in by_group[g]]
        if candidates:
            g = min(candidates,key=lambda g:(len(by_group[g]),center[g]!=h))
            at = row[5]+9*(phase[g]-phase[h])
            by_group[g][c] = (t,"pose",g,1,ACTION,at,at+8*MS)

    public = [r for r in aligned if r[1]!="pose"]
    fair,base = public.copy(),public.copy()
    original = set(aligned)
    for g,seq in enumerate(by_group):
        require(len(seq)==45,"incomplete group")
        fair.extend(seq.values())
        for i,row in enumerate(seq.values()):
            if (g<290 and i%9 not in (2,6)) or (g>=290 and row in original):
                base.append(row)
    plans = [aligned,sorted(fair),sorted(base)]
    require(set(base)<=set(aligned)&set(fair),"changed base")
    for plan,tier in zip(plans,[(290,80,35),(0,45,45),(0,35,35)]):
        _,slack,_,_ = verify(plan,tiers=tier,phase_ns=phase)
        require(slack["pose"]>=MS,"insufficient tail")
    return plans,phase


if __name__=="__main__":
    plans,phase = make()
    for name,plan in zip(("aligned","fair","base"),plans):
        groups = [[] for _ in phase]
        for t,k,g,n,size,at,due in plan:
            if k=="pose":
                groups[g].append((at//100000000,t//9+4768))
        for loss in (0,1):
            safe,miss,gap = zip(*(impact(s,loss) for s in groups))
            print(name,loss,"outage ns",min(safe),"misses",max(miss),"gap ns",max(gap))
    if len(sys.argv)==2:
        export(plans,phase,Path(sys.argv[1]))
