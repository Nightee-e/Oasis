"""Independent audit of paired path coverage, with a fixed-history wait sensitivity."""
from collections import Counter
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "analysis" / "fitted-observations.jsonl"
MS, PERIOD, LIMIT = 1_000_000, 25_000_000, 50_000_000
CUTS = (0, 5, 10, 15, 20, 25)
OK, BUSY, FIRST, LAST = "ok", "busy", "relay-late", "viewer-late"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def minimum_repairs(lane):
    """Make every two adjacent positions hit at least once. None cannot be repaired."""
    best = {True: 0}
    for status in lane:
        allowed = (True,) if status == OK else (False,) if status is None else (True, False)
        nxt = {}
        for previous, cost in best.items():
            for take in allowed:
                if take or previous:
                    price = cost + int(take and status != OK)
                    nxt[take] = min(nxt.get(take, price), price)
        best = nxt
    if not best:
        raise ValueError("no repair on the given schedule")
    return min(best.values())


def inspect(row):
    paths = row["stage_path_ns"]
    require(len(paths) == 160 and all(len(p) == 2 for p in paths), "layout")
    require(sum(p is not None for pair in paths for p in pair) == 200, "planned count")
    busy = {(g, k): t for g, k, hop, t in row["stage_omissions_ns"] if hop == 0}
    tally, releases = Counter(), {}
    status = []
    prior = {}
    for g, pair in enumerate(paths):
        state = []
        for k, p in enumerate(pair):
            if p is None:
                state.append(None)
                continue
            call, relay, send, viewer, reply, _ = p
            if call is None:
                require(p == [None]*6 and (g, k) in busy and k in prior, "unexpected omission")
                stamp = busy.pop((g, k))
                last, read, done = prior[k]
                elapsed = (g-last)*PERIOD
                require(0 <= stamp < done-elapsed, "not blocked by a recorded response")
                releases[g, k] = done-elapsed
                tally["one_apart"] += g-last == 1
                tally["unread"] += read > elapsed+stamp
                tally["awaiting_reply"] += read <= elapsed+stamp
                result = BUSY
            else:
                require(relay is not None and reply is not None and 0 <= call <= relay <= reply,
                        "invalid first hop")
                require(viewer is None or (send is not None and relay <= send <= viewer),
                        "invalid second hop")
                if k in prior:
                    last, _, done = prior[k]
                    require(done <= (g-last)*PERIOD+call, "overlap")
                prior[k] = g, relay, reply
                result = FIRST if relay > LIMIT else LAST if viewer is None or viewer > LIMIT else OK
            tally[result] += 1
            state.append(result)
        status.append(state)
    require(not busy, "unused omission record")
    tally["on_time"] = sum(OK in pair for pair in status)
    tally["repair"] = sum(minimum_repairs(lane) for lane in zip(*status))
    for g in range(159):
        missed = 0
        for k in (0, 1):
            causes = tuple(sorted(s for s in (status[g][k], status[g+1][k]) if s is not None))
            require(causes, "uncovered by design")
            if OK not in causes:
                missed += 1
                tally["+".join(causes)+"_pair"] += 1
        tally["missing_lanes"] += missed
        tally["both_missing"] += missed == 2
        tally["uncovered"] += missed > 0
    for cut in CUTS:
        # Optimistically convert each newly free busy slot into an instantaneous success,
        # retaining every other outcome. No extra traffic or queueing is simulated.
        free = {key for key, delay in releases.items() if delay <= cut*MS}
        tally[cut, "free"] = len(free)
        for k in (0, 1):
            tally[cut, k] = sum(lane == k for _, lane in free)
        success = [[status[g][k] == OK or (g, k) in free for k in (0, 1)] for g in range(160)]
        tally[cut, "timely"] = sum(map(any, success))
        tally[cut, "covered"] = sum(all(a or b for a, b in zip(u, v))
                                    for u, v in zip(success, success[1:]))
    return tally


def read():
    rows = list(map(json.loads, DATA.read_text(encoding="utf-8").splitlines()))
    require(Counter((r["case"], r["trial"]) for r in rows) ==
            Counter((key, i) for key in ("BX", "FX") for i in range(1, 5)), "unexpected batch")
    for r in rows:
        shares = (36,)*4 if r["case"] == "BX" else (37, 38, 37, 32)
        require(r["stage_Bps"] == [b*1024 for b in shares] and r["stage_rate"] == 50, "settings")
    return rows


def main():
    rows = read()
    for case in ("BX", "FX"):
        total = Counter()
        for r in rows:
            if r["case"] == case:
                counts = inspect(r)
                print(case, r["trial"], counts["on_time"], counts[0, "covered"], counts["repair"])
                total.update(counts)
        print(case, {k: v for k, v in total.items() if isinstance(k, str)})
        for cut in CUTS:
            print(cut, *(total[cut, k] for k in (0, 1, "free", "timely", "covered")))


if __name__ == "__main__":
    main()
