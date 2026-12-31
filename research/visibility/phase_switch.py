"""Check exported shared-phase plans for omissions and inconsistent activation."""
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from uniform_clock import G, require
from erasure_clock import load
from phase_bridge import TIERS, validate


def allowed(sample_epoch, grant, slot_mode, layer, authorized):
    """Model a timely, unique decision for one nominal sampling second.

    A grant here is a trusted input (epoch, mode) or None. No wire protocol
    or agreement mechanism is inferred from a local mode choice.
    """
    if not authorized:
        return False
    if layer == "base":
        return True
    return (layer == "bonus" and slot_mode in ("aligned","fair")
            and grant == (sample_epoch,slot_mode))


def receive(folder):
    plans, labels = [], []
    phase = None
    for label in TIERS:
        path = Path(folder)/(label+".csv")
        with path.open(newline="", encoding="ascii") as stream:
            rows = list(csv.reader(stream))
        require(rows[0][-1] == "layer", "layer column")
        plan, current = load_rows(rows)
        require(phase is None or phase == current, "different sampling phases")
        phase = current
        plans.append(plan)
        labels.append([r[-1] for r in rows[1:]])
    fixed = set(plans[-1])
    for rows, tags in zip(plans,labels):
        for row, tag in zip(rows,tags):
            expected = ("base" if row in fixed else "bonus") if row[1]=="pose" else "public"
            require(tag == expected, "changed layer")
    return plans, phase


def load_rows(rows):
    # erasure_clock.load also rejects a group with two different shifts.
    return load((",".join(row[:-1])+"\n" for row in rows))


def windows(plans, minimum=34):
    # Prepare every nominal second transition. A missing bonus only subtracts
    # from the full mode. Invariant base reservations cannot be reassigned.
    masks = []
    for plan in plans:
        v = [0]*G
        for _,kind,g,_,_,at,_ in plan:
            if kind=="pose":
                v[g] |= 1 << (at//100000000)
        masks.append(v)
    for a,f,b in zip(*masks):
        require((a & f & b) == b and bin(b).count("1")==minimum, "coverage")
    # The proof above covers arbitrary subsets. Also report the exact minimum
    # on each of the nine boundaries when each individual table is intact.
    for label,first in zip(TIERS,masks):
        for other,second in zip(TIERS,masks):
            low = 90
            for x,y in zip(first,second):
                n = bin(x).count("1")
                low = min(low,n)
                for t in range(90):
                    n += ((y>>t)&1)-((x>>t)&1)
                    low = min(low,n)
            require(low >= minimum, "seam")
            yield label,other,low


def compare(plans):
    indexed = [{t:(g,at) for t,k,g,_,_,at,_ in p if k=="pose"} for p in plans]
    a,f,b = indexed
    require(all(a[t] == f[t] == b[t] for t in b), "changed reservation")
    common = sum(a[t] == f[t] for t in f)-len(b)
    conflict = sum(a[t][0] != f[t][0] for t in f)
    return len(b), common, conflict, len(a)-len(f)


if __name__ == "__main__":
    plans, phase = receive(sys.argv[1])
    stats = validate(plans,phase)
    require(min(r[3] for r in stats) >= 1000000, "no propagation allowance")
    print("base, equal optional, different slots, aligned only", *compare(plans))
    for row in windows(plans):
        print(*row)
