"""Independent D generation checks. Local application receipts only."""
import csv
import json
import sys
from pathlib import Path

US = 25_000
FIRST, LAST = 80, 96
SHAPES = {
    (160, 160): ("Cut", 0, 2),
    (192, 160): ("Overlap", 2, 2),
    (176, 144): ("Split", 1, 1),
    (160, 144): ("OldSilent", 0, 1),
    (176, 128): ("NewSilent", 1, 0),
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def deliveries(row):
    """Reconstruct sender plans by counts. Both edges are local to their own side."""
    ends = row["ends"]
    check(row["mode"] == "D" and len(ends) == 10, "unexpected plan")
    shape = tuple(len(ends[i]["received_us"]) for i in (7, 9))
    check(shape in SHAPES, "unknown copy counts")
    name, a, b = SHAPES[shape]
    check(name == row["switch"], "plan disagrees with tag")
    counts = [[2]*FIRST+[a]*(LAST-FIRST)+[0]*(160-LAST),
              [0]*FIRST+[b]*(LAST-FIRST)+[2]*(160-LAST)]
    copies = [[{} for _ in range(160)] for _ in range(2)]
    for edge, repetitions in enumerate(counts):
        expected = sum(repetitions)
        for direction in (0, 1):
            sender = 6+2*edge+direction
            received = ends[sender ^ 1]["received_us"]
            ack = ends[sender]["ack_us"]
            check(len(received) == len(ack) == expected, "incorrect length")
            check(all(isinstance(r, int) and isinstance(x, int) and 0 <= r <= x
                      for r, x in zip(received, ack)), "invalid receipt")
            start = 0
            for g, n in enumerate(repetitions):
                if n:
                    copies[direction][g][edge] = min(received[start:start+n])
                start += n
    return name, copies


def age(times):
    """Largest age just before an update after the initial one, in the rounded log."""
    # Arrival of generation g or a newer one ends the age of g-1 or older.
    check(0 <= times[0] < US, "need generation 0 before generation 1")
    finish = None
    peak = 0
    for g in reversed(range(1, len(times))):
        at = g*US+times[g]
        finish = at if finish is None else min(at, finish)
        peak = max(peak, finish-(g-1)*US)
    return peak


def delay_bounds(copies):
    """Arbitrary loss of one edge per generation in the 16-generation overlap."""
    paths = []
    for timeline in copies:
        check(len(timeline) == 160, "missing generation")
        for g, events in enumerate(timeline):
            check(events, "no received copy")
            if FIRST <= g < LAST:
                check(set(events) == {0, 1}, "no redundant edge")
        paths.append([max(e.values()) for e in timeline])
    return paths


def measure(row):
    check(row["kib"] == [56, 56, 56, 28, 28, 28], "caps")
    name, copies = deliveries(row)
    pose = [row["ends"][i ^ 1]["received_us"] for i in range(6)]
    check(all(len(seq) == 140 and all(isinstance(x, int) and x >= 0 for x in seq)
              for seq in pose), "pose count")
    best = [[min(e.values()) for e in timeline] for timeline in copies]
    masks = delay_bounds(copies) if name in ("Overlap", "Split") else None
    return dict(plan=name, pose_late=sum(x > 8000 for seq in pose for x in seq),
                pose_C_late=sum(x > 8000 for x in pose[4]), pose_max_us=max(map(max, pose)),
                to_C_late=sum(x > 50000 for x in best[0]), from_C_late=sum(x > 50000 for x in best[1]),
                stage_max_us=max(map(max, best)), age_us=max(map(age, best)),
                masked_late=sum(x > 50000 for d in masks for x in d) if masks else None,
                masked_max_us=max(map(max, masks)) if masks else None,
                masked_age_us=max(map(age, masks)) if masks else None)


def audit(rows):
    out = [measure(row) for row in rows]
    plans = [r["plan"] for r in out]
    check(sorted(plans) == sorted([s[0] for s in SHAPES.values()]*2), "case coverage")
    check(plans[:5] == plans[5:][::-1], "expected opposite orders")
    return out


def initial():
    rows = (Path(__file__).with_name("handoff-windows.jsonl")
            .read_text(encoding="utf-8-sig").splitlines())
    return [r for r in map(json.loads, rows)
            if r["mode"] == "D" and r["switch"] in ("Cut", "Overlap")
            and r["kib"][1:3] == [56, 56]]


def local(lines):
    rows = []
    for line in lines:
        if line.lstrip().startswith("{"):
            record = json.loads(line)
            if "ends" not in record:
                raise ValueError("need local application receipts, not the public meter summary")
            rows.append(record)
    return audit(rows)


if __name__ == "__main__":
    if sys.argv[1:] == ["--first"]:
        data = [measure(r) for r in initial()]
    elif len(sys.argv) == 1:
        sys.stdin.reconfigure(encoding="utf-8-sig")
        data = local(sys.stdin)
    else:
        raise SystemExit("python -IB analysis/split_check.py < local-split-output.txt")
    writer = csv.DictWriter(sys.stdout, fieldnames=list(data[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
