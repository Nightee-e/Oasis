"""Replay identical Core placements over request/response and pre-opened streams."""
from collections import Counter
from pathlib import Path
import json
import runpy

HERE = Path(__file__).resolve().parent
base = runpy.run_path(str(HERE/"relay_check.py"))
inspect = base["inspect"]


def wire(row):
    bins, sizes = row["wire"]["bins"],row["wire"]["sizes"]
    assert len(bins)==len(sizes)==2
    for side,group in enumerate((row["meter"][:1],row["meter"][1:])):
        assert len(bins[side])==row["hz"]*8//5+2
        assert all(type(v) is int and v>=0 for v in bins[side])
        assert all(n>0 and count>0 for n,count in sizes[side])
        assert sorted(dict(sizes[side]).items())==list(map(tuple,sizes[side]))
        assert sum(bins[side])==sum(n*count for n,count in sizes[side])==sum(v[0] for v in group)


def summarize(rows,hz,limit):
    order = [(t,k,w==50) for t,k,w in base["codec_order"]() if hz==60 or k==1]
    assert [(r["trial"],r["case"],r["stream"]) for r in rows] == order
    for r in rows:
        assert (r["limit"],r["hz"],r["width"])==(limit,hz,50)
        wire(r)
    n = hz*8//5
    for k in ((1,8,9,7) if hz==60 else (1,)):
        for stream in (False,True):
            sub = [r for r in rows if (r["case"],r["stream"])==(k,stream)]
            results = [inspect(r)[0] for r in sub]
            totals = sum(results,Counter())
            rejections = sum(sum(x) for r in sub for x in r["rejected"])
            assert totals["offered"]==n*16*4 and totals["received"]==totals["ack"]
            assert totals["received"]+rejections==totals["offered"]
            print(hz,limit,k,"stream" if stream else "rpc",
                  "received/timely/worst",totals["received"],totals["timely"],
                  min(totals[i] for i in range(16)),
                  "B/delivery",round(totals["charged"]/totals["received"],3),
                  "fresh %",round(100*totals["covered"]/(1500*10**6*16*4),3),
                  "hold ms",round(max(c["hold",i] for c in results for i in range(16))/1e6,3))
            if k==1:
                target = 867 if hz==60 else 578
                sides = [side for r in sub for side in r["wire"]["bins"]]
                samples = sorted(x for side in sides for x in side[1:-1])
                item = max(s for r in sub for side in r["wire"]["sizes"] for s,_ in side)
                print("max directional mean with edges",round(max(map(sum,sides))/n,3),
                      "p99/max in period",samples[(len(samples)*99-1)//100],samples[-1],
                      "above",target,sum(x>target for x in samples),"of",len(samples),
                      "outside",sum(side[0]+side[-1] for side in sides),"max datagram",item)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    for name,hz,limit in (("fast",60,1000000),("limited",60,128000),("ninety",90,1000000)):
        rows=(HERE/f"stream-{name}.jsonl").read_text(encoding="utf8").splitlines()
        summarize(list(map(json.loads,rows)),hz,limit)
