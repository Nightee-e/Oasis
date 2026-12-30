"""Independent P/W comparison and exact dispatch delay for balanced two-route snapshots."""
from collections import Counter
from fractions import Fraction as F
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "analysis" / "wait-observations.jsonl"
MS = 1_000_000
DEADLINE = 50*MS
PERIOD = 25*MS


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def balanced(g, lane, swapped):
    return (g - (lane ^ int(swapped))) % 8 in {0, 1, 3, 4, 6}


def delay_bound(service):
    """Milliseconds, one outstanding call per route, immediate dispatch when available."""
    if not 0 <= service <= 40:
        raise ValueError("service outside the sustainable interval")
    return max(0, service - 25, 3*service - 100)


def scripted(service, turns=4):
    """Worst case with every call occupying its lane for the full service interval."""
    starts = [25*(8*k//5) for k in range(5*turns)]
    free = worst = 0
    for due in starts:
        actual = max(due, free)
        worst = max(worst, actual - due)
        free = actual + service
    return worst


def keysets(hits):
    gens = {g for g, k in hits}
    lanes = [{i for g, lane in hits if lane == k for i in (g-1, g) if 0 <= i < 159}
             for k in (0, 1)]
    return dict(copies=hits, generations=gens,
                covered=lanes[0] & lanes[1], empty=set(range(159)) - lanes[0] - lanes[1])


def inspect(r):
    wait = r["stage_wait"]
    paths = r["stage_path_ns"]
    check(len(paths) == 160 and r["stage_swap"] == (r["trial"] % 2 == 0), "plan")
    check(r["case"] == "FX" and r["stage_Bps"] == [37*1024, 38*1024, 37*1024, 32*1024], "budget")
    pending = {(g, k): (start, end) for g, k, start, end in r["stage_wait_ns"]}
    check(len(pending) == len(r["stage_wait_ns"]) and (wait or not pending), "wait data")
    skipped = {(g, k) for g, k, hop, _ in r["stage_omissions_ns"] if hop == 0}
    hits, prev, sent, waited_hits, late = set(), {}, set(), set(), set()
    stats = Counter()
    for g, pair in enumerate(paths):
        check(len(pair) == 2, "expected two lanes")
        for k, p in enumerate(pair):
            check((p is not None) == balanced(g, k, r["stage_swap"]), "schedule mismatch")
            if p is None:
                continue
            call, receive, forward, read, ack, _ = p
            key = (g, k)
            check((call is None) == (key in skipped), "skipped mismatch")
            if key in pending:
                start, end = pending[key]
                check(k in prev and start >= 0, "no earlier call")
                stats["waits"] += 1
                stats["ack_already_logged"] += prev[k] <= g*PERIOD + start
                if end is None:
                    check(call is None, "called after wait expired")
                else:
                    check(start <= end < PERIOD and prev[k] <= g*PERIOD + end
                          and call is not None and end <= call, "invalid release")
                    stats["resumed"] += 1
            if call is None:
                check((not wait or key in pending) and p == [None]*6, "unexpected unsent")
                continue
            check(0 <= call <= receive <= ack and g*PERIOD + call >= prev.get(k, 0), "overlap")
            gap = call - max(0, prev.get(k, 0) - g*PERIOD)
            stats["ack_over40"] += ack-call > 40*MS
            stats["dispatch_gap_over5"] += gap > 5*MS
            stats["call_over20"] += call > 20*MS
            stats["missing_read"] += read is None
            stats["transit_over30"] += read is not None and read-call > 30*MS
            prev[k] = g*PERIOD + ack
            sent.add(key)
            if read is not None:
                check(receive <= forward <= read, "invalid read")
            if read is not None and read <= DEADLINE:
                hits.add(key)
                if key in pending:
                    waited_hits.add(key)
            else:
                late.add(key)
    check(set(pending) <= (sent | skipped), "unknown wait")
    check(len(skipped) + len(sent) == 200, "wrong volume")
    stats["unsent"] = len(skipped)
    stats["sent_late"] = len(late)
    stats["resumed_timely"] = len(waited_hits)
    stats["resumed_only"] = sum((g, 1-k) not in hits for g, k in waited_hits)
    result = keysets(hits)
    without = keysets(hits - waited_hits)
    for key in result:
        stats[key] = len(result[key])
        stats["without_"+key] = len(without[key])
    return result, stats, set(pending), late


def pairs():
    rows = list(map(json.loads, DATA.read_text(encoding="utf-8").splitlines()))
    check([(r["trial"], r["stage_wait"]) for r in rows] ==
          [(i, flag == "W") for i, order in enumerate(("PW", "WP", "WP", "PW"), 1) for flag in order],
          "batch order")
    for trial in range(1, 5):
        p, w = sorted((r for r in rows if r["trial"] == trial), key=lambda r: r["stage_wait"])
        left, a, _, _ = inspect(p)
        right, b, pending, late = inspect(w)
        changes = Counter()
        for key in left:
            changes[key+"_gained"] = len(right[key] - left[key])
            changes[key+"_lost"] = len(left[key] - right[key])
        lost = left["copies"] - right["copies"]
        changes["loss_waited"] = len(lost & pending)
        changes["loss_unsent"] = len(lost - late)
        changes["loss_late_no_wait"] = len((lost & late) - pending)
        lost_g = left["generations"] - right["generations"]
        changes["lost_generation_no_wait"] = len(lost_g - {g for g, k in pending})
        for key, hits in (("p", left["copies"]), ("w", right["copies"])):
            changes[key+"_duplicates"] = len(hits) - len({g for g, _ in hits})
        yield trial, a, b, changes


def main():
    totals = [Counter(), Counter(), Counter()]
    for trial, p, w, diff in pairs():
        print(trial, [(a["copies"], a["generations"], a["covered"], a["empty"]) for a in (p, w)],
              [(diff[k+"_gained"], diff[k+"_lost"]) for k in ("copies", "generations", "covered", "empty")],
              "W no wait on lost generation", diff["lost_generation_no_wait"])
        for label, stats in (("P", p), ("W", w)):
            print(label, "calls / ack>40 / gap>5 / call>20 / transit>30 / no read",
                  200-stats["unsent"], *(stats[k] for k in ("ack_over40", "dispatch_gap_over5",
                                         "call_over20", "transit_over30", "missing_read")))
        for t, row in zip(totals, (p, w, diff)):
            t.update(row)
    for label, total in zip(("P", "W", "change"), totals):
        print(label, dict(total))
    for service in (25, 30, 35, F(75, 2), 38, 39, 40):
        delay = delay_bound(service)
        check(scripted(service) == delay, "dispatch envelope")
        print("service / delay / transit", float(service), float(delay), float(50-delay))


if __name__ == "__main__":
    main()
