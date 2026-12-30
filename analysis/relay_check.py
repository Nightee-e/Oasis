"""Replay a fixed two-way Core relay run against each slot's nominal deadline."""
from collections import Counter
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = ((1,1,0), (1,8,0), (1,1,1), (1,8,1),
         (1,4,1), (2,4,1), (4,4,1), (8,4,1), (2,4,1), (4,4,1))
MS = 1_000_000


def phase(case, slot):
    peers, _, gap = CASES[case]
    if case < 8:
        return gap*slot
    return (slot%peers)*(8//peers)+slot//peers


def groups(case):
    peers, limit, _ = CASES[case]
    batches = []
    for slot in range(8):
        if (slot//peers) % limit == 0:
            batches.append(list(range(slot, min(8,slot+limit*peers), peers)))
    return sorted(batches, key=lambda batch: phase(case,batch[-1]))


def coverage(trace):
    """Union of times with an available sample younger than 30 ms."""
    cursor, end = 100*MS, 1600*MS
    covered = longest = 0
    for arrival,sample in sorted(trace):
        start = max(cursor,arrival)
        stop = min(end,sample+30*MS)
        if stop > start:
            covered += stop-start
            longest = max(longest,start-cursor)
            cursor = stop
    return covered, max(longest,end-cursor)


def hold(trace):
    """Longest gap between usable updates in [0,1600 ms], including both ends."""
    previous, latest, worst = 0, -1, 0
    for arrival,sample in sorted(trace):
        if arrival > 1600*MS:
            break
        if sample > latest:
            worst = max(worst,arrival-previous)
            previous,latest = arrival,sample
    return max(worst,1600*MS-previous)


def inspect(row):
    case, span = row["case"], row["span_ns"]
    hz = row.get("hz",60)
    assert hz in (60,90)
    batches = groups(case)
    events = row["events"]
    assert span >= 2*10**9 and len(events) == (hz*8//5)*len(batches)*2
    assert len(row["meter"]) == 9
    for amount,gate,lag in row["meter"]:
        assert min(amount,gate,lag) >= 0 and gate+lag <= span+MS
    counts = Counter(charged=sum(t[0] for t in row["meter"]))
    timely = [0]*8
    traces = [[] for _ in range(16)]
    for index,(call,read,ack) in enumerate(events):
        tick,group = divmod(index//2, len(batches))
        start = tick*10**9//hz
        slots = batches[group]
        assert start+phase(case,slots[-1])*MS <= call <= span
        assert read is None or call <= read <= span
        assert ack is None or (read is not None and read <= ack <= span)
        for slot in slots:
            sample = start+phase(case,slot)*MS
            deadline = sample+8*MS
            stream = 8*(index%2)+slot
            counts["offered"] += 1
            counts["expired"] += call > deadline
            counts["ack"] += ack is not None
            if read is not None:
                traces[stream].append((read,sample))
                counts["received"] += 1
                counts["within_call_8ms"] += read-call <= 8*MS
                if read <= deadline:
                    counts["timely"] += 1
                    counts[stream] += 1
                    timely[slot] += 1
                    counts["in" if index%2 else "out"] += 1
    for i,trace in enumerate(traces):
        covered,longest = coverage(trace)
        counts["covered"] += covered
        counts["gap"] = max(counts["gap"],longest)
        counts["hold",i] = hold(trace)
    return counts, timely


def report(rows,limit,shift=False,capacity=False):
    order = [(trial, (step + (trial//2)*4)%8)
             for trial in range(4)
             for step in (range(8) if trial%2 == 0 else reversed(range(8)))]
    if shift:
        order = [(trial,(5,8,6,9)[(trial+i)%4]) for trial in range(4) for i in (0,1,3,2)]
    if capacity:
        order = [(i,7) for i in range(4)]
        for row in rows:
            hub,*others = row["rejected"]
            assert len(others)==8 and all(x==[0,0] for x in others)
            assert hub == [sum(x[1] is None for x in row["events"][::2]),0]
            assert all(x[1] is not None for x in row["events"][1::2])
        print("hub RPC rejections", [r["rejected"][0][0] for r in rows])
    assert [(r["trial"],r["case"]) for r in rows] == order
    assert all(r["limit"] == limit for r in rows)
    print("hub B/s",limit)
    for case in dict.fromkeys(k for _,k in order):
        runs = [r for r in rows if r["case"] == case]
        results,slots = zip(*(inspect(r) for r in runs))
        totals = sum(results,Counter())
        gate = [round(sum(r["meter"][0][j] for r in runs)/MS,2) for j in (1,2)]
        print(case, "offered/received/ack/timely/expired/within8ofcall/out/in",
              *(totals[k] for k in ("offered","received","ack","timely","expired",
                                    "within_call_8ms","out","in")),
              "per slot", list(map(sum,zip(*slots))), "B/received",
              round(totals["charged"]/totals["received"],3) if totals["received"] else None,
              "worst /384", min(totals[i] for i in range(16)),
              "fresh %", round(100*totals["covered"]/(1500*MS*16*4),4),
              "longest gap ms", round(max(r["gap"] for r in results)/MS,3),
              "max hold ms", round(max(r["hold",i] for r in results for i in range(16))/MS,3),
              "hub gate+lag ms", gate)


def codec_order():
    return [(trial,(1,8,9,7)[(trial+i)%4],width)
            for trial in range(4) for i in (0,1,3,2)
            for width in ((50,102) if trial%2 else (102,50))]


def report_codec(rows,limit):
    assert [(r["trial"],r["case"],r["width"]) for r in rows] == codec_order()
    assert all(r["limit"]==limit for r in rows)
    for case in (1,8,9,7):
        for width in (102,50):
            runs = [r for r in rows if (r["case"],r["width"])==(case,width)]
            results = [inspect(r)[0] for r in runs]
            total = sum(results,Counter())
            rejects = sum(sum(pair) for r in runs for pair in r["rejected"])
            assert total["offered"] == 6144 and total["ack"] == total["received"]
            print(limit,case,width,"received",total["received"],"rejected",rejects,
                  "timely",total["timely"],[r["timely"] for r in results],
                  "worst",min(total[i] for i in range(16)),
                  "B/received",round(total["charged"]/total["received"],3),
                  "hold ms",round(max(r["hold",i] for r in results for i in range(16))/MS,3),
                  "fresh %",round(100*total["covered"]/(1500*MS*16*4),4))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    for name,limit in (("fast",1_000_000),("limited",128_000)):
        for prefix in ("","shift-"):
            data = (HERE/("relay-"+prefix+name+".jsonl")).read_text(encoding="utf8")
            report([json.loads(line) for line in data.splitlines()],limit,bool(prefix))
        data = (HERE/("relay-codec-"+name+".jsonl")).read_text(encoding="utf8")
        report_codec(list(map(json.loads,data.splitlines())),limit)
    rows = list(map(json.loads,(HERE/"relay-capacity.jsonl").read_text().splitlines()))
    limits = (192000,320000,128000,256000)
    assert [r["limit"] for r in rows] == [v for v in limits for _ in range(4)]
    for limit in sorted(limits):
        report([r for r in rows if r["limit"]==limit],limit,capacity=True)
