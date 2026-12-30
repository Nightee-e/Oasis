"""Rebuild anonymous per-round counts from local binary UDP traces, or audit the published CSV."""
from collections import Counter
from pathlib import Path
from struct import iter_unpack
import csv
import sys

ROOT = Path(__file__).resolve().parent
DEAD = 8_000_000
N = 10000
GEN = 60
ORDER = [0,7,2,5,4,3,6,1]
FIELDS = ["index","width","compact","phased","packets","payload_bytes","failed",
          "not_read","timely","late_call","late_decode","from_call","perfect","worst",
          "call95_ns","read50_ns","read95_ns","read99_ns","service95_ns","last_ns","max_error_um"]
COUNTS = ["index","tick","failed","not_read","timely","late_call","late_decode","from_call"]


def check(ok,why):
    if not ok:
        raise ValueError(why)


def settings(i):
    x = (ORDER+ORDER[::-1])[i]
    return (8 if x&1 else 1,int(bool(x&2)),int(bool(x&4)))


def read_csv(path):
    with path.open(encoding="utf-8") as f:
        return [{k:int(v) for k,v in row.items()} for row in csv.DictReader(f)]


def phase_table():
    with (ROOT/"bundle-inputs.csv").open() as f:
        data = next(row for row in csv.reader(f) if row[:3] == ["40","60","1"])
    out = [i for i,value in enumerate(data[6:]) for _ in range(int(value))]
    check(len(out)==1580 and len(data)==56,"phase table")
    return out


def quant(values,p):
    return values[(len(values)*p-1)//100] if values else -1


def rebuild(folder, dest, paired):
    bins = phase_table()
    meta = []
    if paired:
        meta = read_csv(folder/"waits.csv")
        check([(r["pair"],r["short"]) for r in meta]==[(i,b) for i in range(8)
              for b in (i%2,1-i%2)],"pairing")
        suffixes = [str(r["pair"])+"-"+str(r["short"]) for r in meta]
        runs = [read_csv(folder/"pairs"/f"run{x}.csv")[0] for x in suffixes]
    else:
        runs = read_csv(folder/"run.csv")
    check(len(runs)==16,"truncated experiment")
    name = "pose-wait-mac.csv" if paired else "pose-udp-mac.csv"
    sections = "pose-wait-frames.csv" if paired else "pose-frames.csv"
    with (dest/name).open("x",newline="") as s, (dest/sections).open("x",newline="") as f:
        summary,frames = [csv.writer(dst,lineterminator="\n") for dst in (s,f)]
        summary.writerow(FIELDS+(['pair','short','elapsed_ns','cpu_ns'] if paired else []))
        frames.writerow(COUNTS)
        for i,run in enumerate(runs):
            w,c,h = (8,1,1) if paired else settings(i)
            check((w,c,h)==(run["width"],run["compact"],run["phased"]),"input order")
            groups = N//w
            raw = ((folder/"pairs"/f"p{suffixes[i]}"/"00.bin") if paired else
                   (folder/"times"/f"{i:02}.bin")).read_bytes()
            check(len(raw)==groups*GEN*24,"trace length")
            success = [0]*groups
            calls,reads,services = [],[],[]
            lines = iter_unpack("<QQQ",raw)
            totals = Counter()
            previous = last = 0
            for tick in range(GEN):
                counts = Counter()
                for group in range(groups):
                    call,done,seen = next(lines)
                    at = (tick*50+(bins[group*w//8] if h else 0))*1_000_000//3
                    check(call>=max(previous,at) and (done>=call or not done),"send order")
                    previous = done or call
                    last = max(last,call,done,seen)
                    calls.append(call-at)
                    if not done:
                        check(not seen,"received without send")
                        counts["failed"] += 1
                    elif not seen:
                        counts["not_read"] += 1
                    else:
                        check(seen>=call,"received before call")
                        reads.append(seen-at)
                        services.append(seen-call)
                        counts["from_call"] += seen-call<=DEAD
                        if seen-at<=DEAD:
                            counts["timely"] += 1
                            success[group] += 1
                        elif call-at>DEAD:
                            counts["late_call"] += 1
                        else:
                            counts["late_decode"] += 1
                frames.writerow([i,tick]+[counts[k] for k in COUNTS[2:]])
                totals.update(counts)
            check(run["send_failed"]==totals["failed"] and not run["rejected"],"run counters")
            for times in (calls,reads,services):
                times.sort()
            packets = GEN*groups
            app = (packets-totals["failed"])*(12+w*(16 if c else 38))
            summary.writerow([i,w,c,h,packets,app]+[totals[k] for k in COUNTS[2:]]+
                             [success.count(GEN),min(success),quant(calls,95),quant(reads,50),
                              quant(reads,95),quant(reads,99),quant(services,95),last,run["max_error_um"]]+(list(meta[i].values()) if paired else []))
            print(i,totals["timely"]*w,totals["not_read"]*w,quant(reads,95)/1e6,flush=True)


def audit(folder=ROOT,paired=False):
    rows = read_csv(folder/("pose-wait-mac.csv" if paired else "pose-udp-mac.csv"))
    frames = read_csv(folder/("pose-wait-frames.csv" if paired else "pose-frames.csv"))
    check(len(rows)==16 and len(frames)==16*GEN,"size")
    result = {}
    for i,r in enumerate(rows):
        w,c,h = (8,1,1) if paired else settings(i)
        if paired:
            check((r["pair"],r["short"])==(i//2,(i//2)%2 ^ (i%2)), "pair order")
            check(min(r["elapsed_ns"],r["cpu_ns"])>0,"process clocks")
        groups = N//w
        check((r["index"],r["width"],r["compact"],r["phased"])==(i,w,c,h),"order")
        batch = frames[i*GEN:(i+1)*GEN]
        for t,f in enumerate(batch):
            check((f["index"],f["tick"])==(i,t) and min(f.values())>=0,"frame")
            check(sum(f[k] for k in COUNTS[2:7])==groups,"denominator")
            check(f["timely"]<=f["from_call"]<=groups-f["failed"]-f["not_read"],"time origin")
        check(all(r[k]==sum(f[k] for f in batch) for k in COUNTS[2:]),"counts")
        check(r["packets"]==groups*GEN and r["payload_bytes"]==
              (r["packets"]-r["failed"])*(12+w*(16 if c else 38)),"traffic")
        check(0<=r["max_error_um"]<=1000*c,"distortion")
        check(0<=r["worst"]<=GEN and 0<=r["perfect"]<=groups,"identities")
        check(r["worst"]*groups<=r["timely"]<=GEN*groups-(groups-r["perfect"]),"bounds")
        check(r["read50_ns"]<=r["read95_ns"]<=r["read99_ns"]<=r["last_ns"],"quantiles")
        result.setdefault((w,c,h,r["short"]) if paired else (w,c,h),[]).append(r)
    return result


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] in ("base","pairs"):
        folder = Path(sys.argv[3])
        rebuild(Path(sys.argv[2]),folder,sys.argv[1]=="pairs")
    elif len(sys.argv) == 1:
        folder = ROOT
    else:
        raise SystemExit("audit_pose_udp.py [base|pairs RAW_FOLDER EXISTING_EMPTY_DEST]")
    if (folder/"pose-udp-mac.csv").exists():
        for key,rows in sorted(audit(folder).items()):
            print(key, "timely poses, unread poses, late call, late after call, perfect slots, worst, read p95 ms",
                  [(r["timely"]*key[0],r["not_read"]*key[0],r["late_call"]*key[0],
                    r["late_decode"]*key[0],r["perfect"]*key[0],r["worst"],r["read95_ns"]/1e6) for r in rows])
    if (folder/"pose-wait-mac.csv").exists():
        for key,rows in sorted(audit(folder,True).items()):
            print("wait",key,"timely", [r["timely"]*8 for r in rows],"sum",sum(r["timely"]*8 for r in rows),
                  "perfect", [r["perfect"]*8 for r in rows],"CPU",
                  sum(r["cpu_ns"] for r in rows)/sum(r["elapsed_ns"] for r in rows))
