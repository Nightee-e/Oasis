"""Check relative Windows UDP times against the same three Mac D64 calendars."""
from bisect import bisect_left
import csv
from itertools import permutations
from pathlib import Path
import runpy
from struct import iter_unpack
import sys

HERE = Path(__file__).resolve().parent
MAC = HERE.parent/"research"/"visibility"
m = runpy.run_path(str(MAC/"trunk_replay.py"))
ORDER = [(i,j) for i,row in enumerate(permutations((3,12,14))) for j in row]
FIELDS = ("trial lag read ready_1ms local_8ms fixed_8ms pooled_8ms call_late ready_late "
          "max_ns perfect_groups worst_group used_only_8ms after_call_8ms").split()


def assign(jobs,slots):
    """Dual to slot-first EDF: earliest unused eligible slot in deadline order."""
    # Each job's feasible set is a contiguous interval on the sorted slot list.
    successor = list(range(len(slots)+1))

    def unused(i):
        while successor[i] != i:
            successor[i] = successor[successor[i]]
            i = successor[i]
        return i

    count = 0
    for due,ready in sorted(jobs):
        i = unused(bisect_left(slots,ready))
        if i < len(slots) and slots[i]+4032 <= due:
            count += 1
            successor[i] = unused(i+1)
    return count


def rebuild(root):
    out = csv.writer(sys.stdout,lineterminator="\n")
    out.writerow(FIELDS)
    raw = root/"trunk-win"
    for i,j in ORDER:
        path = root/f"slots-{j}.csv"
        slots,table = m["calendar"](path,j)
        active = [t+lap*1500000000 for lap in range(3) for t in sorted(
            int(t) for t,c in csv.reader(path.read_text().splitlines()) if int(c)<1250)]
        assert len(active) == 3*30*1250
        folder = raw/f"{i}-{j}"
        assert folder.with_suffix(".csv").read_text().splitlines()[1] == "8,1,1,0,0,1000"
        capture = folder/"00.bin"
        result = m["replay"](capture,slots,table,j,True)
        bins = m["phases"](j)
        jobs = []
        fixed = after = 0
        for k,(call,done,seen) in enumerate(iter_unpack("<QQQ",capture.read_bytes())):
            tick,group = divmod(k,1250)
            nominal = (tick*50+bins[group])*10**6
            assert nominal//3 <= call <= done
            if not seen:
                continue
            due = 3*(nominal//3+8_000_000)
            jobs.append((due,3*seen))
            after += seen <= call+8_000_000
            at = nominal + table[tick%30,group]
            fixed += (3*seen <= at and at+4032 <= due)
        tight = assign(jobs,active)
        assert (len(jobs),fixed,assign(jobs,slots)) == (result[0],result[3],result[4])
        assert fixed <= tight <= result[4] <= after
        out.writerow([i,j,*result,tight,after])


def check(path):
    rows = m["audit"]["read_csv"](path)
    assert [(r["trial"],r["lag"]) for r in rows] == ORDER
    for r in rows:
        assert 0 <= r["fixed_8ms"] <= r.get("used_only_8ms",r["pooled_8ms"]) <= r["pooled_8ms"]
        assert r["pooled_8ms"] <= r["local_8ms"] <= r.get("after_call_8ms",r["read"]) <= r["read"] <= 75000
        assert 0 <= r["call_late"] <= r["ready_late"] <= r["read"]
        n,p = r["worst_group"],r["perfect_groups"]
        assert 0 <= n <= 60 and 0 <= p <= 1250
        assert p*60+(1250-p)*n <= r["fixed_8ms"] <= 75000-(1250-p)
        assert (p==1250) == (n==60)
    for j in (3,12,14):
        runs = [r for r in rows if r["lag"]==j]
        print(path.name,j,{k:sum(r[k] for r in runs) for k in FIELDS[2:9]+FIELDS[12:] if k in runs[0]},
              "worst group",min(r["worst_group"] for r in runs),"worst ns",max(r["max_ns"] for r in runs))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    if len(sys.argv) == 2:
        rebuild(Path(sys.argv[1]))
    else:
        check(MAC/"trunk-shift-mac.csv")
        check(HERE/"trunk-windows.csv")
