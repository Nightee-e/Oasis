"""Who benefits when both ends gate optional work? One direction, trusted fixed masks."""
from collections import Counter
from pathlib import Path
from runpy import run_path
import csv
import sys

HERE = Path(__file__).resolve().parent
q = run_path(str(HERE/"optional_spacing.py"))
m,B,K,S,P,NS,BYTE,check = (q[k] for k in ("m","B","K","SPACING","PERIOD","NS","BYTE","check"))
HALF = 500000


def masks(root,gate):
    """Read by nominal generation. The last position may protect a wrapped job."""
    rows = [r for r,_ in q["load"](root,gate)]
    stamps = q["forward"](rows,S,P,192)
    check(stamps is not None,"response")
    counts = (root/"slots.bin").read_bytes()
    starts = m["m"]["clock"](counts,list(map(int,(root/"carry.txt").read_text().split())))
    raw = (root/(gate+"-rotated.bin")).read_bytes()
    candidates,good = set(),set()
    boundary = starts[next(r.position for r in rows if not r.optional)]+9000*B
    for r,t in reversed(list(zip(rows,stamps))):
        x = starts[r.position]
        if not r.optional:
            boundary = x
            continue
        g = m["s"]["at"](raw,r.position)
        c = (x//B-m["PHASE"][g])//100%90
        check((g,c) not in candidates,"duplicate")
        candidates.add((g,c))
        cap = ((100*B+boundary)*BYTE)//NS
        if cap>=r.lo:
            check(t<=cap,"additional jitter could change admission")
            good.add((g,c))
    return candidates,good


def groups(ids):
    return {g for g,c in ids}


def sender(ids):
    return {x for x in ids if sum(x)%2==0}


def accepts(src,g,half=HALF):
    return (half+(src+g)%half)%3!=0


def receiver(ids,src=HALF-1):
    return {(g,c) for g,c in ids if accepts(src,g)}


def separate(total,counts,allowed,receivers):
    """Arbitrary allowed batches and arbitrary receiver groups, fixed marginal sizes."""
    positive = sorted((v for v in counts if v),reverse=True)
    need = max(0,allowed-(total-sum(positive)))
    used = 0
    for n in positive:
        if need<=0:
            break
        need -= n
        used += 1
    return max(0,used+receivers-len(counts)),min(len(positive),allowed,receivers)


def common_delta(universe,old,new,count):
    """Sharp change in number of groups for the *same* batch mask of size count."""
    bins = Counter((g,(g,c) in old,(g,c) in new) for g,c in universe)
    dp = [(0,0)]
    n = 0
    for g in sorted(groups(universe)):
        a,b,c,d = [bins[g,i,j] for i,j in ((0,0),(1,0),(0,1),(1,1))]
        entries = a+b+c+d
        n += entries
        nxt = [(n,-n)]*(min(count,n)+1)
        for k in range(min(entries,count)+1):
            # Zero change if no covered batch is chosen or both sides get one.
            both = (k>=1 and d>0) or (k>=2 and b>0 and c>0)
            signs = []
            if k<=a or both:
                signs.append(0)
            if b and 1<=k<=a+b:
                signs.append(-1)
            if c and 1<=k<=a+c:
                signs.append(1)
            low,high = min(signs),max(signs)
            for i,(x,y) in enumerate(dp[:count-k+1]):
                l,h = nxt[i+k]
                nxt[i+k] = min(l,x+low),max(h,y+high)
        dp = nxt
    return dp[count]


def distribution(group_sets,k=K,half=HALF):
    """Scan three residue classes before the wrap and each distinct wrap point."""
    check(3<=k<=half-2,"domain")
    flat = half-k+1
    weights = [(s,(flat+2-s)//3) for s in range(3)]
    weights.extend((s,1) for s in range(flat,half))
    out = Counter()
    for s,num in weights:
        key = tuple(sum(accepts(s,g,half) for g in subset) for subset in group_sets)
        out[key] += num
    allowed = half-((2*half-1)//3-(half-1)//3)
    check(sum(out.values())==half,"source count")
    for j,subset in enumerate(group_sets):
        check(sum(key[j]*n for key,n in out.items())==allowed*len(subset),"rotation")
    return out


FIELDS = ("gate table candidate offered admitted groups g244 g246 send_batches receive_groups "
          "separate_low separate_high joint_low joint_high parity_low parity_high "
          "same_mask_min_change same_mask_max_change mixed_lost mixed_gained "
          "region_min region_max region_sum regions_less regions_same regions_more").split()


def report(a,b):
    for gate in ("early","original"):
        universe,old = masks(a,gate)
        compare,new = masks(b,gate)
        check(universe==compare,"changed optional IDs")
        send = sender(universe)
        joint = receiver(send)
        check(joint=={(g,c) for g,c in universe if q["mixed"](g,c)},"mask")
        nr = sum(accepts(HALF-1,g) for g in range(K))
        low,high = common_delta(universe,old,new,len(joint))
        active = [groups(sender(x)) for x in (old,new)]
        hist = distribution(active)
        less = sum(n for (x,y),n in hist.items() if y<x)
        more = sum(n for (x,y),n in hist.items() if y>x)
        before,after = [groups(x & joint) for x in (old,new)]
        for j,(name,candidate) in enumerate((("repaired",old),("fair",new))):
            got = candidate & joint
            check(len(got)==sum(q["mixed"](g,c) for g,c in candidate),"nominal mask")
            counts = Counter(g for g,c in candidate)
            cells = [counts[g] for g in range(K)]
            sizes = separate(len(universe),cells,len(send),nr)
            common = separate(len(universe),cells,len(joint),K)
            eligible = len(active[j])
            region = [key[j] for key in hist]
            total = sum(key[j]*n for key,n in hist.items())
            yield (gate,name,len(universe),len(joint),len(got),len(groups(got)),
                   *[sum(g==v for g,c in got) for v in (244,246)],len(send),nr,*sizes,*common,
                   max(0,eligible+nr-K),min(eligible,nr),low,high,len(before-after),len(after-before),
                   min(region),max(region),total,less,HALF-less-more,more)


if __name__=="__main__":
    w = csv.writer(sys.stdout,lineterminator="\n")
    w.writerow(FIELDS)
    w.writerows(report(*map(Path,sys.argv[1:])))
