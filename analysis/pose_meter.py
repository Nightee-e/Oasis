"""Audit reciprocal Core pose publication. The sample starts before each pair of calls."""
from collections import Counter
import json
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ORDERS = ((0,25,60), (25,60,0), (60,0,25), (60,25,0), (25,0,60), (0,60,25))


def check(row):
    hz, span = row["hz"], row["span_ns"]
    sent = row["admitted"]
    offered = 3*hz
    assert len(sent) == offered and span >= 3_250_000_000
    assert len(row["charged"]) == 2 and min(row["charged"]) >= 0
    accepted = set()
    delays = []
    for i,(at,left,right) in enumerate(sent):
        assert (not i or at >= sent[i-1][0]) and i*10**9//hz <= at <= span
        delays.append(at-i*10**9//hz)
        for side,ok in enumerate((left,right)):
            assert type(ok) is bool
            if ok:
                accepted.add((side,i))
    seen = set()
    by_plan = by_call = 0
    for side,i,arrival in row["arrived"]:
        assert (side,i) in accepted and (side,i) not in seen
        assert sent[i][0] <= arrival <= span
        seen.add((side,i))
        by_call += arrival-sent[i][0] <= 8_000_000
        by_plan += arrival-i*10**9//hz <= 8_000_000
    return Counter(offered=2*offered, accepted=len(accepted), received=len(seen),
                   by_call=by_call, by_plan=by_plan, charged=sum(row["charged"])), delays


def report(rows, paired):
    if paired:
        conditions = [(25,False), (25,True), (60,False), (60,True)]
        plan = [(t+1, *conditions[(t+i)%4]) for t in range(4) for i in (0,1,3,2)]
    else:
        plan = [(t, hz, None) for t, order in enumerate(ORDERS,1) for hz in order]
    assert [(r["trial"],r["hz"],r.get("thread_wait")) for r in rows] == plan
    for hz,thread in sorted({(h,w) for _,h,w in plan}):
        group = [r for r in rows if r["hz"] == hz and r.get("thread_wait") == thread]
        counts, waits = zip(*(check(r) for r in group))
        totals = sum(counts, Counter())
        delays = sorted(sum(waits, []))
        print(hz, thread, dict(totals), "received", [c["received"] for c in counts])
        if delays:
            print("launch ms median / p95", median(delays)/1e6, delays[len(delays)*95//100]/1e6,
                  "bytes per delivery", round(totals["charged"]/totals["received"], 3))
            print("launches over 1 ms", sum(t > 1_000_000 for t in delays), "of", len(delays),
                  "max ms", delays[-1]/1e6)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    for f in ("paired-meter", "paired-wait"):
        records = (HERE/(f+".jsonl")).read_text(encoding="utf-8").splitlines()
        report(list(map(json.loads,records)), f == "paired-wait")
