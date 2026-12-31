"""Keep the same 35 reservations in a uniform 45 and a priority 80/35 service."""
from collections import defaultdict
from pathlib import Path
import csv
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from erasure_clock import audit, build, impact
from uniform_clock import ACTION, BYTE, G, MS, PERIOD, TICK, require, verify
from phase_bridge import export

K = 290


def key(packet):
    return packet[5]//(100*TICK)


def gain(samples, c):
    """Reduction in the sum of squared circular gaps, omitting a factor of two."""
    left = min((c-t) % 90 for t in samples)
    right = min((t-c) % 90 for t in samples)
    return left*right


def construct(priority, phase):
    # Group by nominal period and sampling phase, not physical machine.
    low = [set() for _ in range(G)]
    high = [[] for _ in range(K)]
    free, busy = defaultdict(list), defaultdict(list)
    fixed, fair = [], []
    for packet in priority:
        _,kind,g,_,_,at,_ = packet
        if kind != "pose" or g >= K:
            if kind == "pose":
                low[g].add(key(packet))
            fixed.append(packet)
            fair.append(packet)
        else:
            t = at - phase[g]*9
            j,rem = divmod(t,PERIOD)
            if rem < 100*TICK:
                busy[j,g % 4].append(packet)
            else:
                high[g].append(packet)
                if rem in (141*TICK,166*TICK,191*TICK):
                    free[j,g % 4].append(packet)

    def assign(packet,g):
        start,_,old,_,size,at,due = packet
        delta = 9*(phase[g]-phase[old])
        require(key(packet) not in low[g] and old % 4 == g % 4, "duplicate")
        low[g].add(key(packet))
        fair.append((start,"pose",g,1,size,at+delta,due+delta))

    previous = []
    for p in range(4):
        previous.clear()
        low_ids = list(range(K+(p-K) % 4,G,4))
        moved = 0
        for j in range(40):
            slots = free[j,p]
            if not slots:
                continue
            # 73 high colours need 210 extra free slots, 72 need 240.
            count = 80-len(slots)
            require(count in (7,8), "unexpected high count")
            c = key(slots[0])
            available = [g for g in low_ids if c not in low[g] and len(low[g])<45]
            available.sort(key=lambda g:(len(low[g]),-gain(low[g],c),g))
            require(len(available) >= count, "too few distinct free targets")
            for g in available[:count]:
                packet = slots[moved % len(slots)]
                moved += 1
                high[packet[2]].remove(packet)
                assign(packet,g)
        require(moved in (210,240), "free handoff")
        # Bridge long gaps before allocating remaining busy slots.
        candidates = {key(busy[j,p][0]):j for j in range(40)}
        windows = []
        for g in low_ids:
            samples = sorted(low[g])
            for left,right in zip(samples, samples[1:]+[samples[0]+90]):
                if right-left > 5:
                    choices = [t for t in range(left+1,right)
                               if t % 90 in candidates and max(t-left,right-t) <= 5]
                    require(choices, "unbridgeable")
                    windows.append((len(choices),left,right,g,choices))
        for _,left,right,g,choices in sorted(windows):
            step = min(choices,key=lambda t:(-len(busy[candidates[t % 90],p]),
                                              abs(2*t-left-right)))
            j = candidates[step % 90]
            require(busy[j,p], "bridge capacity")
            assign(busy[j,p].pop(),g)

        def scarce(j):
            if not busy[j,p]:
                return 0
            c = key(busy[j,p][0])
            return sum(c not in low[g] for g in low_ids)
        for j in sorted(range(40),key=scarce):
            slots = busy[j,p]
            if not slots:
                continue
            c = key(slots[0])
            available = [g for g in low_ids if c not in low[g] and len(low[g])<45]
            available.sort(key=lambda g:(len(low[g]),-gain(low[g],c),g))
            if len(available) < len(slots):
                # A final unfilled colour may already have a base sample here.
                # Move one earlier busy slot to it and use the vacated colour now.
                for dest in low_ids:
                    if len(available) == len(slots):
                        break
                    if len(low[dest]) == 45 or c not in low[dest]:
                        continue
                    for idx,earlier in previous:
                        old = fair[idx][2]
                        if c in low[old] or old in available or key(earlier) in low[dest]:
                            continue
                        low[old].remove(key(earlier))
                        assign(earlier,dest)
                        fair[idx] = fair.pop()
                        available.append(old)
                        break
            require(len(available) >= len(slots), ("too few targets",j,p))
            for packet,g in zip(slots,available):
                previous.append((len(fair),packet))
                assign(packet,g)
        require(all(len(low[g]) == 45 for g in low_ids), "low balance")

    for row in high:
        # Shed unused free opportunities first, then designate ten optional ones.
        while len(row) > 35:
            n = len(row)
            i = min(range(n),key=lambda i:((key(row[i])-key(row[i-1])) % 90)*
                    ((key(row[(i+1)%n])-key(row[i])) % 90))
            if n == 45:
                fair.extend(row)
            row.pop(i)
        fixed.extend(row)
    repair(fair, fixed, phase)
    return priority, sorted(fair), sorted(fixed)


def repair(fair, fixed, phase):
    # Exchange two bonus owners of the same phase, preserving both deadlines.
    baseline = {r[0] for r in fixed}
    samples = [set() for _ in range(G)]
    movable = defaultdict(dict)
    for i,row in enumerate(fair):
        if row[1] == "pose":
            g, c = row[2], key(row)
            samples[g].add(c)
            if row[0] not in baseline and g >= K:
                movable[g%4,c][g] = i

    def violations(s):
        r = sorted(s)
        t = r+[r[0]+90,r[1]+90]
        return [(a,z) for a,b,z in zip(r,t[1:],t[2:]) if b-a>5 or z-a>7]

    def changed(i,g):
        start,_,old,_,size,at,due = fair[i]
        delta = (phase[g]-phase[old])*9
        if at+delta+MS <= start and start+size*BYTE <= due+delta-MS:
            return start,"pose",g,1,size,at+delta,due+delta

    def exchange(g, left, right, n):
        for t in range(left+1,right):
            c = t % 90
            if c in samples[g]:
                continue
            take = movable[g%4,c]
            for q in sorted(samples[g]):
                give = movable[g%4,q]
                if g not in give or len(violations(samples[g]-{q}|{c})) >= n:
                    continue
                for h in sorted(take):
                    if q in samples[h] or violations(samples[h]-{c}|{q}):
                        continue
                    i,j = take[h],give[g]
                    x,y = changed(i,g),changed(j,h)
                    if x is None or y is None:
                        continue
                    fair[i],fair[j] = x,y
                    take[g],give[h] = take.pop(h),give.pop(g)
                    samples[g] = samples[g]-{q}|{c}
                    samples[h] = samples[h]-{c}|{q}
                    return True
        return False

    for g in range(K,G):
        while True:
            bad = violations(samples[g])
            if not bad or not any(exchange(g,a,b,len(bad)) for a,b in bad):
                break
        require(not violations(samples[g]), "unresolved circular gap")


def report(plans, phase):
    priority, fair, fixed = plans
    audit(1,priority,phase)
    require(set(fixed) <= set(priority) and set(fixed) <= set(fair), "base identity")
    held = {(q[0],q[4]) for q in priority}
    require(all((q[0],q[4]) in held for q in fair), "outside original slots")
    require(all(set(r for r in p if r[1] != "pose") ==
                set(r for r in priority if r[1] != "pose") for p in (fair,fixed)), "public time")
    for name,plan,tiers in (("priority",priority,(K,80,35)),("fair",fair,(0,45,45)),
                            ("base",fixed,(0,35,35))):
        _, slack, _, _ = verify(plan, tiers=tiers, phase_ns=phase)
        require(slack["pose"] >= MS, "insufficient tail")
        group = [[] for _ in range(G)]
        for row in plan:
            if row[1] == "pose":
                group[row[2]].append((key(row), row[0]//9+8*ACTION))
        for label,groups in (("high",group[:tiers[0]]),("other",group[tiers[0]:])):
            if groups:
                for e in (0,1):
                    safe, run, gap = zip(*(impact(sorted(z),e) for z in groups))
                    yield (name,label,e,len(groups),len(groups[0])-e,slack["pose"]//9,
                           min(safe),max(run),max(gap))


if __name__ == "__main__":
    original, phases = build(1)
    plans = construct(original, phases)
    output = csv.writer(sys.stdout,lineterminator="\n")
    output.writerow(("mode,band,loss,groups,floor,tail_ns,one_outage_ns,misses,gap_ns").split(","))
    output.writerows(report(plans, phases))
    if len(sys.argv)==2:
        export(plans, phases, Path(sys.argv[1]))
