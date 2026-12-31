"""One activation time for two gate policies. No change of policy during activation."""
from pathlib import Path
import sys

from switch_calendar import K, T, check, radius, read_pair, seams


def bounds(extra,size):
    gains = sorted(extra)
    return sum(gains[:size]),sum(gains[len(gains)-size:])


def common(policies):
    valid = [t for t in range(len(policies[0][0])) if all(not bad[t] for bad,_ in policies)]
    check(valid,"no common activation")
    r = [min(h[t] for _,h in policies) for t in valid]
    return valid[r.index(max(r))],max(r)


def profile(old,new,k):
    mandatory = {job for job,(t,_) in new.items() if t-job[0]<54}
    check(mandatory==old.keys(),"mandatory set")
    base,extra = [0]*k,[0]*k
    for job in new:
        (base if job in mandatory else extra)[job[1]] += 1
    return base,extra


def version_counts(old,center,h):
    result = [0,0]
    for (nominal,_),(tick,_) in old.items():
        service = (tick-center+h)%T-h
        if service<h:
            result[service-(tick-nominal)>=0] += 1
    return tuple(result)


def audit(src,dst):
    carry = (src/"carry.txt").read_bytes()
    check(carry==(dst/"carry.txt").read_bytes(),"public reservations")
    fees = list(map(int,carry.split()))
    policies = []
    prior = {}
    for name in ("original","early"):
        a,x,b,y = read_pair(src,dst,name+"-rotated")
        prior[name] = x
        base,extra = profile(x,y,K)
        for table in (x,y):
            for key,(t,k) in table.items():
                remaining = (key[0]+63-t)*13888-fees[t%T]-(k+1)*596
                check(remaining>=(124992 if key in x else 62496),"deadline")
        strict = seams(x,y,T)[3]
        policies.append((strict,radius([u!=v for u,v in zip(a,b)])))
        full = [v+w for v,w in zip(base,extra)]
        print(name,"floor and groups at floor before, after",min(base),base.count(min(base)),
              min(full),full.count(min(full)))
        print("groups with options",K-extra.count(0),"max additions per group",max(extra))
        for g in (244,246):
            print(g,base[g],sorted(t//100 for t,i in y.keys()-x.keys() if i==g))
        for size in (0,125,625,1125,1250):
            print("eligible, min/max extra",size,*bounds(extra,size))
    t,h = common(policies)
    print("common strict gates",sum(not a and not b for a,b in zip(policies[0][0],policies[1][0])))
    print("common center, radius, inclusive interval",t,h,t-h,t+h)
    print("individual radii at common center",*(r[t] for _,r in policies))
    for name,old in prior.items():
        print(name,"old/new nominal versions in skew interval",*version_counts(old,t,h))


if __name__=="__main__":
    audit(*map(Path,sys.argv[1:]))
