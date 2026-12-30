"""Audit clock and exit observations against each other and the prior steady-state tables."""
from csv import DictReader
from itertools import product
from pathlib import Path
from runpy import run_path
import sys

HERE = Path(__file__).resolve().parent
N = 900000
BIT = (0, 1)
KEY = "trial side stride prep guard".split()


def capacity():
    joint = run_path(str(HERE.parent/"research/visibility/joint_input.py"))
    price, slots, _, carry = joint["pattern"](90, 3)
    assert (price,len(slots),sum(slots)) == (596,9000,112500)
    assert sum(n > 0 and c == 0 for n,c in zip(slots,carry)) == 72
    for ns,expected in [(0,0),(1,72),(100,279),(1000,2201),(3000,5584)]:
        start = (ns*13888*9 + 999999)//1000000
        kept = sum(max(0,n*price-max(0,start-c))//price for n,c in zip(slots,carry))
        assert sum(slots)-kept == expected


def index(path, fields, keys):
    result = {}
    with path.open(encoding="ascii", newline="") as f:
        for line in DictReader(f):
            r = {k:int(v) for k,v in line.items()}
            key = tuple(r[k] for k in fields)
            if key in result or r["late"] or r["lost"]:
                raise ValueError((path, key))
            result[key] = r
    if set(result) != set(keys):
        raise ValueError(f"incomplete or unexpected conditions in {path}")
    return result


def verify(clock, udp):
    ticks = index(clock, KEY, product(range(4), BIT, range(-4,1), BIT, BIT))
    runs = index(udp, KEY+["lanes"], product(range(4), [1], (-2,0), BIT, BIT, (1,2)))
    with (HERE.parent/"research/visibility/fair-summary.csv").open(encoding="ascii") as f:
        old = {(r["case"],r["rule"]):r for r in DictReader(f)
               if (r["source"],r["fast"],r["plan"]) == ("two","1","3")}
    for r in ticks.values():
        assert 0 <= r["cut"] <= r["delayed"] <= r["busy"] <= 72000
        assert r["cut"] <= r["miss"]-r["ideal_miss"] <= N
        assert r["min"] <= r["ideal_min"] <= 720
        assert r["stale"] >= r["ideal_stale"]
        assert 0 <= r["p50_ns"] <= r["p99_ns"] <= r["p999_ns"] <= r["max_ns"] <= r["sum_ns"]
    print("clock: case prep guard ideal_miss miss cut min run gap_ticks stale_ticks p99_max_ns")
    for sync,prep,guard in product(BIT, repeat=3):
        case = "sync" if sync else "mixed"
        rows = [r for r in ticks.values() if (r["stride"]<0,r["prep"],r["guard"]) == (sync,prep,guard)]
        def agg(key, op=sum):
            return op(r[key] for r in rows)
        if not prep:
            base = old[case, "60" if guard else "base"]
            assert (N*len(rows)-agg("ideal_miss"), agg("ideal_min",min), agg("ideal_run",max),
                    agg("ideal_gap",max), agg("ideal_stale"), agg("ideal_tail",max)) == tuple(
                int(base[k]) for k in "done worst streak max_gap stale worst_stale".split())
        print(case,prep,guard,agg("ideal_miss"),agg("miss"),agg("cut"),agg("min",min),
              agg("run",max),agg("gap",max),agg("stale"),agg("p99_ns",max))
    for key,r in runs.items():
        assert N-ticks[key[:-1]]["ideal_miss"] == r["selected"]
        assert sum(r[k] for k in ("failed","missing","late_decode","in_time")) == r["selected"]
        assert 0 <= r["both"] <= r["return_fit"] <= r["call_fit"] <= r["selected"]
        assert 0 <= r["in_time"]-r["both"] <= r["selected"]-r["return_fit"]
        assert 0 <= r["late_call"] <= r["late_return"] <= r["selected"]-r["failed"]
        assert r["late_call"] <= r["missing"]+r["late_decode"]
        assert 0 <= r["min"]*1250 <= r["in_time"] <= N
    print("UDP: stride prep guard lanes selected late_call missing late_decode in_time both min run max_gap_ms")
    for stride,prep,guard,lanes in product((-2,0),BIT,BIT,(1,2)):
        rows = [runs[t,1,stride,prep,guard,lanes] for t in range(4)]
        print(stride,prep,guard,lanes,*(sum(r[k] for r in rows) for k in
              "selected late_call missing late_decode in_time both".split()),
              min(r["min"] for r in rows),max(r["miss_run"] for r in rows),
              max(r["decode_gap_ns"] for r in rows)/1e6)
    print("UDP totals: lanes selected failed missing late_decode in_time both")
    for lanes in (1,2):
        rows = [r for k,r in runs.items() if k[-1]==lanes]
        print(lanes, *(sum(r[f] for r in rows) for f in
              "selected failed missing late_decode in_time both".split()))
    print("paired: field single_more equal double_more")
    for field in ("in_time","call_fit","return_fit","both"):
        diff = [r[field]-runs[k[:-1]+(2,)][field] for k,r in runs.items() if k[-1]==1]
        print(field,sum(x>0 for x in diff),diff.count(0),sum(x<0 for x in diff))
    return ticks, runs


def hosts(win, mac):
    a,b = win
    c,d = mac
    for k,r in a.items():
        assert all(r[f]==c[k][f] for f in r if f.startswith("ideal_") or f=="busy")
    for k,r in b.items():
        assert r["selected"]==d[k]["selected"]
    print(f"{len(a)} ideal schedules and {len(b)} selection counts agree")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    capacity()
    if sys.argv[1:]:
        verify(*map(Path,sys.argv[1:]))
    else:
        mac = HERE.parent/"research/visibility"
        print("Windows")
        win = verify(HERE/"dispatch-clock.csv", HERE/"dispatch-udp.csv")
        print("Mac")
        hosts(win,verify(mac/"exit-clock-mac.csv",mac/"exit-udp-mac.csv"))
