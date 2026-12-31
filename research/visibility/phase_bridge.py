"""One set of per-group sample phases for Windows aligned and fair tables."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from erasure_clock import impact, shifted
from uniform_clock import ACTION, BYTE, G, MS, PERIOD, TICK, read_table, require, verify

TIERS = {"aligned": (306,79,34), "fair": (0,45,45), "base": (0,34,34)}


def read_pair(aligned, fair):
    with open(aligned, encoding="ascii", newline="") as stream:
        a = list(read_table(csv.reader(stream)))
    with open(fair, encoding="ascii", newline="") as stream:
        rows = list(csv.reader(stream))
    require(rows[0][-1] == "layer", "expected layer")
    f = list(read_table(row[:-1] for row in rows))
    fixed = []
    for packet, row in zip(f, rows[1:]):
        label = row[-1]
        require(label in (("base","bonus") if packet[1]=="pose" else ("public",)),
                "layer mismatch")
        if label != "bonus":
            fixed.append(packet)
    return a,f,fixed


def families():
    # 41/42 blocks of five, followed by blocks of three, for each phase.
    center = list(range(G))
    for p in range(4):
        low = iter(range(306+(p-306) % 4, G, 4))
        heads = range(p,306,4)
        for j,h in enumerate(heads):
            for _ in range(4 if j < 118-len(heads) else 2):
                center[next(low)] = h
    return center


def retime(a, f, fixed, protect):
    """Permute two buckets in both calendars with exactly the same bijection."""
    by_a = {r[0]:r for r in a}
    by_f = {r[0]:r for r in f}
    source = {}
    windows = defaultdict(list)
    busy = set()
    center = families()
    for t,kind,g,_,_,at,_ in a:
        if kind != "pose":
            continue
        busy.add((g,at))
        if at % PERIOD in (116*TICK,216*TICK):
            require(t in by_f and by_f[t][5] == at and by_f[t][1] == "pose", "bucket")
            require(center[by_f[t][2]] == center[g], "unrelated substitution")
            windows[at].append(t)
    require(len(windows) == 80, "missing bucket")
    earliest_shift = [0]*G
    for at,times in sorted(windows.items(), key=lambda item:item[0] % PERIOD):
        modulus = 77 if (at//PERIOD) % 4 < 2 else 76
        order = sorted(times, key=lambda t:47*(center[by_a[t][2]]//4) % modulus)
        if protect and at % PERIOD == 116*TICK:
            # A missed preceding busy sample makes this particular gap sensitive.
            for rank,t in enumerate(times):
                g = by_a[t][2]
                if g < 306 and (g,at-100*TICK) not in busy:
                    pos = order.index(t)
                    if pos > rank:
                        order.insert(rank,order.pop(pos))
        if protect and at % PERIOD == 216*TICK:
            order = sorted(times, key=lambda t:max(earliest_shift[by_a[t][2]],
                                                    earliest_shift[by_f[t][2]]))
        for new,old in zip(times,order):
            source[old] = new
            if at % PERIOD == 116*TICK:
                for g in (by_a[old][2],by_f[old][2]):
                    earliest_shift[g] = max(earliest_shift[g],new+ACTION*BYTE-at-7*MS)
    require(set(source) == set(source.values()), "not a permutation")

    def move(plan):
        return sorted((source.get(row[0], row[0]), *row[1:]) for row in plan)
    return move(a), move(f), move(fixed)


def interval(a, f):
    headroom = [999999]*G
    tail = [8000000]*G
    for plan in (a,f):
        for start,kind,g,_,size,at,due in plan:
            if kind == "pose":
                headroom[g] = min(headroom[g],(start-at-MS)//9)
                tail[g] = min(tail[g],(due-start-size*BYTE)//9)
    require(min(headroom) >= 0, "original not ready")
    return headroom, tail


def common(triple, mode):
    if mode in ("spread","protected"):
        triple = retime(*triple, protect=(mode=="protected"))
    else:
        require(mode == "original", "mode")
    headroom, tail = interval(*triple[:2])
    maxima = [l+r for l,r in zip(headroom,tail)]
    if mode != "original":
        require(min(maxima) >= 1000000, "incompatible phase")
    phase = [0]*G if mode=="original" else headroom
    return [list(shifted(plan,phase)) for plan in triple], phase, min(maxima), sum(
        t < 1000000 for t in maxima)


def validate(plans, phase):
    a, f, base = plans
    require(set(base) <= set(a) and set(base) <= set(f), "missing original base")
    require({x for x in a if x[1] != "pose"} == {x for x in f if x[1] != "pose"},
            "changed public demand")
    require({x[0] for x in f} <= {x[0] for x in a}, "unreserved transmission")
    reports = []
    for (label,tier),plan in zip(TIERS.items(),plans):
        _, slack, _, _ = verify(plan, tiers=tier, phase_ns=phase)
        seq = [[] for _ in range(G)]
        for t,k,g,n,size,at,_ in plan:
            if k == "pose":
                require(t % 9 == 0, "fractional start")
                seq[g].append((at//(100*TICK), t//9+8*size))
        for loss in (0,1,11):
            measurements = [impact(row,loss) for row in seq]
            for band,part in (("high",measurements[:tier[0]]),("other",measurements[tier[0]:])):
                if not part:
                    continue
                safe, runs, gaps = zip(*part)
                reports.append([label,band,loss,slack["pose"]//9,min(safe),max(runs),max(gaps)])
    return reports


def export(plans, phase, folder):
    folder.mkdir(exist_ok=False)
    shared = set(plans[2])
    for name,plan in zip(TIERS,plans):
        with (folder/(name+".csv")).open("w",newline="",encoding="ascii") as f:
            out = csv.writer(f,lineterminator="\n")
            out.writerow("period,kind,id,count,cycle,start_ns,shift_ns,layer".split(","))
            for row in plan:
                t,kind,g,n,_,at,_ = row
                q = at//(100*TICK) if kind == "pose" else 0
                offset = phase[g] if kind == "pose" else 0
                layer = ("base" if row in shared else "bonus") if kind=="pose" else "public"
                out.writerow([at//PERIOD, "reply" if kind=="ack" else kind,
                              g,n,q,t//9,offset,layer])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("aligned")
    p.add_argument("fair")
    p.add_argument("--export", type=Path, help="new directory for the protected version")
    args = p.parse_args()
    original = read_pair(args.aligned,args.fair)
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(("mode,common_max_ns,below_1ms,table,band,loss,tail_ns,"
                  "single_outage_ns,misses,gap_ns").split(","))
    for mode in ("original","spread","protected"):
        plans, phase, ceiling, failures = common(original,mode)
        for row in validate(plans,phase):
            out.writerow([mode,ceiling,failures,*row])
        if mode == "protected" and args.export is not None:
            export(plans,phase,args.export)
