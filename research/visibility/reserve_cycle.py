"""Exact margins while preserving the selected generations and peak age."""
from pathlib import Path
from runpy import run_path
from shutil import copyfile
import csv
import sys

HERE = Path(__file__).resolve().parent
mac = run_path(str(HERE / "retime.py"))
win = run_path(str(HERE.parents[1] / "analysis" / "clock_margin.py"))
s = mac["r"]["core"]
K, T, N, B = s["K"], s["T"], s["N"], win["B"]
check, pack, verify, audit = (s[k] for k in ("check","pack","verify","audit"))
FEE, SLOTS, PHASE, CARRY = s["p"]["J"]["pattern"](90,3)
TIMES = [B*t + CARRY[t] + k*FEE for t,n in enumerate(SLOTS) for k in range(n)]
TIMES += [x+B*T for x in TIMES]
FIELDS = ("source gate assigned miss worst run empty stale peak gap "
          "head tail later_slots same_selection").split()


def early_limit(lag):
    """No proposed selection is used. Intersect a peak requirement with a count cut."""
    total, charged = mac["r"]["charged_jobs"]("early", PHASE, SLOTS, lag)
    check(total == 104998, "throughput")
    low, high = 5735, 5776
    inside = set()
    for i, delay in enumerate(lag):
        n = i // K * 100 + PHASE[i % K]
        if low <= n+delay and n+62 < high:
            inside.add(i)
    mandatory = inside - charged
    check((len(inside), len(mandatory)) == (218,145), "ordinary jobs")
    groups = range(418,468,2)
    options = set()
    for g in groups:
        for j in (55,56,57):
            i = j*K+g
            n = j*100+PHASE[g]
            check(i not in inside, "overlap")
            if j < 57:
                options.update(range(n+lag[i],n+63))
            else:
                # If neither of the preceding generations arrived, age <= 359
                # forces service by offset 49 at the very latest.
                check(low <= n+lag[i] <= n+49 < high, "recovery deadline")
    prior = sum(SLOTS[t] for t in options)
    available = sum(SLOTS[low:high])
    check((prior, available, CARRY[low]) == (8,162,8), "slot counts")
    check(len(mandatory) + len(groups) - prior > available-1, "pressure")
    return B+CARRY[low]


def upper(gate, lag, head, tail, expected):
    """Recheck the unrestricted capacity bound for one excessive margin."""
    extra = max(0, head - int(gate == "early")*B)
    windows = []
    for i, delay in enumerate(lag):
        n = i // K * 100 + PHASE[i % K]
        windows.append(win["window"](TIMES, (n+delay)*B+extra, (n+63)*B-tail, FEE))
    got, forced, capacity = win["certify"](windows, win["assign"](windows,N))
    check(got == expected-1 == N-forced+capacity, "unrestricted upper bound")
    return forced, capacity


def price(raw, lag, gate):
    rows = []
    prep = B if gate == "early" else 0
    for j, start in enumerate(TIMES[:N]):
        g = s["at"](raw,j)
        if g == s["EMPTY"]:
            continue
        t = start // B
        n = t - (t-PHASE[g]) % 100
        i = n // 100 % 90 * K + g
        head = start - (n+lag[i])*B + prep
        tail = (n+63)*B - start - FEE
        rows.append((head,tail))
    return min(h for h,_ in rows), min(l for _,l in rows)


def rebook(gate, raw, lag, head, tail):
    before = verify(raw, PHASE, SLOTS, lag)
    peak = 359 if gate == "early" else 356
    extra = max(0, head - int(gate == "early")*B)
    positions = []
    jobs = mac["intervals"](before, PHASE, lag, peak)
    for i, (r, end) in jobs.items():
        n = i // K * 100 + PHASE[i % K]
        latest_end = min((end+1)*B, (n+63)*B-tail)
        positions.append(win["window"](TIMES, r*B+extra, latest_end, FEE))
    ids = list(jobs)
    order = win["assign"](positions,N)
    check(order.count(-1) == N-len(ids), "fixed selection infeasible")
    output = pack([s["EMPTY"] if x < 0 else ids[x] % K for x in order])
    after = verify(output, PHASE, SLOTS, lag)
    check(bytes(map(bool,after)) == bytes(map(bool,before)), "selection")
    stats, reference = audit(after), audit(before)
    check(stats[:5] == reference[:5] and stats[6:] == reference[6:], "quality")
    check(price(output, lag, gate) == (head,tail), "margins")
    return output, stats, sum(x > y > 0 for x,y in zip(after,before))


def make(stable, bridge, out):
    out.mkdir()
    rows = [FIELDS]
    proofs = [["gate","rejected_head","rejected_tail","forced","capacity"]]
    for name, root in (("stable",stable),("bridge",bridge)):
        dest = out / name
        dest.mkdir()
        for key, values in (("phases",PHASE),("slots",SLOTS)):
            file = key+".bin"
            check((root/file).read_bytes()==bytes(values),"input")
            copyfile(root/file,dest/file)
        for gate in ("original","early"):
            key = gate+"-rotated"
            bound = key+"-bounds.bin"
            lag = (root/bound).read_bytes()
            check(lag == (stable/bound).read_bytes(), "lag mismatch")
            copyfile(root/bound, dest/bound)
            head = 16 if gate == "original" else early_limit(lag)
            raw = (root/(key+".bin")).read_bytes()
            result, stats, later = rebook(gate,raw,lag,head,1680)
            rows.append([name, gate, *stats, head, 1680, later, 1])
            (dest/(key+".bin")).write_bytes(result)
            if name == "stable":
                for h,t in ([(17,0)] if gate == "original" else []) + [(0,1681)]:
                    proofs.append([gate,h,t,*upper(gate,lag,h,t,stats[0])])
    for key, data in (("reserve-cycle.csv",rows),("reserve-cuts.csv",proofs)):
        with (out/key).open("x", newline="", encoding="ascii") as f:
            csv.writer(f, lineterminator="\n").writerows(data)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("reserve_cycle.py STABLE BRIDGE NEW_FOLDER")
    make(*map(Path,sys.argv[1:]))
