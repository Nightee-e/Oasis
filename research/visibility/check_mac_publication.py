"""Check the 36 comparison rows and two formal triples. Published data are aggregates."""
import csv
from pathlib import Path

FILE = Path(__file__).with_name("mac-publication.csv")
ORDER = [(828, 0), (828, 100), (517, 100), (517, 0), (111, 0), (111, 100)]
MODES = {"A": (0, 0), "B": (1, 0), "C": (1, 1), "suite1": (1, 1), "suite2": (1, 1)}


def require(test, description):
    if not test:
        raise ValueError(description)


def check():
    with FILE.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    require(len(rows) == 42, "all rows")
    for group, switches in MODES.items():
        formal = group.startswith("suite")
        order = [(i, 0) for i in (517, 111, 828)] if formal else ORDER + ORDER[::-1]
        subset = [r for r in rows if r["group"] == group]
        require(len(subset) == len(order), group)
        for i, (r, (player, rotation)) in enumerate(zip(subset, order)):
            def ints(*keys):
                return tuple(int(r[k]) for k in keys)

            require(ints("order", "player", "rotation", "wait_us") ==
                    (i+1, player, rotation, 4000 if i >= 6 else 0), "order")
            require(ints("batch", "recheck") == switches, "switches")
            polls, cross, slow, remote = ints("polls", "cross_polls", "slow_polls", "slow_cross_oldest")
            require(polls == 2400 and cross == (2400 if (player == 828) != bool(rotation) else 0),
                    "cross-thread membership")
            require(0 <= remote == slow <= cross, "oldest location")
            require((float(r["p95_ms"]) <= 30) == (slow < polls - 95*polls//100), "quantile/count")
            require(0 < float(r["p95_ms"]) <= float(r["p99_ms"]), "age ordering")
            reads, hits = ints("rechecks", "recovered")
            require(0 < hits <= reads if switches[1] else hits == reads == 0, "rechecks")
            if switches[1]:
                require(0 < float(r["max_bot_p95_ms"]) <= 30 and int(r["bots_over30"]) == 0,
                        "bot summary")
            else:
                require(not r["max_bot_p95_ms"] and not r["bots_over30"], "unavailable metrics")
            if formal:
                require(r["formal_verdict"] == "LOCAL_PASS" and float(r["with_steps_p95_ms"]) <= 30
                        and float(r["p95_ms"]) <= 30 and 5 <= float(r["min_far_hz"]) <= 15
                        and min(float(r[k]) for k in ("min_near_hz", "min_up_hz", "unique_hz")) >= 60,
                        "formal verdict and published subset of checks")
            else:
                require(not r["formal_verdict"], "comparison cannot replace formal trial")
        for start in range(0, len(subset), 6):
            block = subset[start:start+6]
            ages = [float(r["p95_ms"]) for r in block]
            print(group, block[0]["wait_us"], "P95", min(ages), max(ages),
                  "over 30", sum(v > 30 for v in ages), "late polls", sum(int(r["slow_polls"]) for r in block),
                  "max P99", max(float(r["p99_ms"]) for r in block))
    print("total polls", sum(int(r["polls"]) for r in rows))


if __name__ == "__main__":
    check()
