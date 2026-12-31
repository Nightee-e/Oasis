"""Bounds from marginal ranks only, with nonnegative integer nanosecond times."""
import csv
import json
import sys

LIMIT = 8000000


def ranks(n, samples, timely=None):
    # Constraints on the ascending order statistics. Use one-based ranks.
    lower, upper = [0]*n, [max(samples.values())]*n
    for percent, value in samples.items():
        i = (n*percent-1)//100
        lower[i] = max(lower[i],value)
        upper[i] = min(upper[i],value)
    if timely is not None:
        if not 0 <= timely <= n:
            raise ValueError("timely count")
        if timely:
            upper[timely-1] = min(upper[timely-1],LIMIT)
        if timely < n:
            lower[timely] = max(lower[timely],LIMIT+1)
    for i in range(1,n):
        lower[i] = max(lower[i], lower[i-1])
    for i in range(n-2,-1,-1):
        upper[i] = min(upper[i],upper[i+1])
    if any(x > y for x,y in zip(lower,upper)):
        raise ValueError("inconsistent observed ranks")
    return lower,upper


def paired(a, b, maximize, limit=LIMIT):
    i,j = 0,len(b)-1
    hits = 0
    while i < len(a) and j >= 0:
        good = a[i]+b[j] <= limit
        if good == maximize:
            hits += 1
            i += 1
            j -= 1
        elif maximize:
            j -= 1
        else:
            i += 1
    return hits if maximize else len(a)-hits


def paired_counts(planned, called, acked, limit=LIMIT):
    """Before discarding absolute times, count by both origins on one clock."""
    if len(planned) != len(called) or len(planned) != len(acked):
        raise ValueError("unaligned clocks")
    sent = ack = rtt = on_plan = late = 0
    for due, call, end in zip(planned, called, acked):
        if not call:
            if end:
                raise ValueError("ack without call")
            continue
        if call < due or (end and end < call):
            raise ValueError("invalid clock order")
        sent += 1
        late += int(call-due > 1000000)
        if end:
            ack += 1
            rtt += int(end-call <= limit)
            on_plan += int(end-due <= limit)
    return dict(planned=len(planned),sent=sent,late1=late,ack=ack,
                call_ack8=rtt,planned_ack8=on_plan)


def estimate(row):
    n = row["attempted"]
    if n <= 0 or n != row["ack"]:
        raise ValueError("requires a complete round-trip sample")
    x,y = ranks(n,{50:row["p50_ns"],95:row["p95_ns"],100:row["max_ns"]},row["ack8"])
    l,h = ranks(n,{95:row["late95_ns"],100:row["late_max_ns"]})
    return paired(y,h,False), paired(x,l,True)


def summarize(path):
    with open(path,newline="",encoding="ascii") as f:
        rows = list(csv.DictReader(f))
    for hz in (34,45,90):
        for mode in ("single","staged"):
            chosen = [r for r in rows if int(r["hz"])==hz and r["mode"]==mode]
            cols = ("calls","sleeps","cpu_ns","within_025ms","within_1ms",
                    "within_1ms_wire_ready")
            totals = [sum(int(r[k]) for r in chosen) for k in cols]
            def maximum(key):
                return max(int(r[key]) for r in chosen)
            yield (hz,mode,*totals,maximum("late95_ns"),maximum("late_max_ns"),
                   maximum("ready95_ns"),maximum("longest_late_run"))


if __name__ == "__main__":
    for name in sys.argv[1:]:
        if name.endswith(".csv"):
            print("Hz mode calls sleeps CPU_ns call250us call1ms ready1ms worst_p95_ns "
                  "max_ns worst_ready_p95_ns longest_over_1ms")
            for results in summarize(name):
                print(*results)
        else:
            with open(name,encoding="utf-8-sig") as stream:
                for line in stream:
                    if line.strip():
                        row = json.loads(line)
                        print(row["role"],row["hz"],row["attempted"],row["ack8"],*estimate(row))
