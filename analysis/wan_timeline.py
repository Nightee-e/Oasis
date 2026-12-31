"""Separate per-packet application wait from directional travel-time bounds."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wan_check import pair, require

ROLES = {"loop": ("client", "server"), "loop-thread": ("client", "server"),
         "loop-direct": ("mac", "win"),
         "bootstrap": ("client", "server"),
         "paired-iroh": ("mac", "win")}


def index(records, columns, count):
    out = {}
    for row in records:
        require(len(row) == columns and type(row[0]) is int and 0 <= row[0] < count,
                "bad row")
        require(row[0] not in out and all(x is None or type(x) is int for x in row[1:]),
                "duplicate sequence or invalid clock")
        out[row[0]] = row[1:]
    return out


def quantile(values, percentile):
    if not values:
        return None
    value = sorted(values)[(len(values)*percentile+99)//100-1]
    return (value+999)//1000


def unpack(report):
    trace = report["timeline"]
    require(trace["version"] == 1, "timeline version")
    phases = report["phases"]
    tags = [p["hz"] for p in phases for _ in range(p["planned"])]
    sends = index(trace["sends"], 5, len(tags))
    reads = index(trace["reads"], 4, len(tags))
    skips = index(report.get("skipped", []), 3, len(tags))
    require(not (skips.keys() & sends.keys()) and len(skips)+len(sends)==len(tags),
            "unaccounted slot")
    paths = {}
    if "paths" in trace:
        for i, sent, ack in trace["paths"]:
            require(type(i) is int and i in sends and i not in paths, "path index")
            require((ack is None) == (sends[i][3] is None), "path without receipt")
            paths[i] = (sent, ack)
        require(len(paths) == len(sends), "incomplete paths")
    previous = previous_end = None
    for i in range(len(tags)):
        if i in skips:
            due, start = skips[i]
            require(tags[i] == "cap3" and start is not None and start >= previous_end and
                    sum(j < i and (s[3] is None or s[3] >= start)
                        for j, s in sends.items()) >= 3, "unjustified skip")
            previous, previous_end = due, start
            continue
        due, start, end, ack = sends[i]
        require(None not in (due, start, end) and start <= end and
                (ack is None or end <= ack), "send chronology")
        require((i == 0 and due == 0) or (i > 0 and due > previous and
                start >= previous_end), "send order")
        if tags[i] == "cap3":
            require(sum(j < i and (s[3] is None or s[3] > start)
                        for j, s in sends.items()) < 3, "credit exceeded")
        previous, previous_end = due, end
    if report.get("mode") == "pressure":
        for j, row in {**sends, **skips}.items():
            require(row[0] == j//60*9_000_000_000+j%60*100_000_000, "pressure schedule")
    for read, reply, returned in reads.values():
        require(read is not None and ((reply is None and returned is None) or
                (reply is not None and returned is not None and read <= reply <= returned)),
                "reply chronology")
    for p in phases:
        all_slots = [i for i, tag in enumerate(tags) if tag == p["hz"]]
        group = [i for i in all_slots if i in sends]
        done = [i for i in group if sends[i][3] is not None]
        if paths:
            require(dict(Counter(paths[i][0] for i in group)) == p["send_path"] and
                    dict(Counter(paths[i][1] for i in done)) == p["ack_path"], "path counts")
        require(p["sent"] == len(group) and p["received"] == sum(i in reads for i in all_slots)
                and p["ack"] == len(done), "phase counters")
        rtt = [sends[i][3]-sends[i][1] for i in done]
        require([quantile(rtt, k) for k in (50, 95, 100)] == p["rtt_us"] and
                quantile([sends[i][1]-sends[i][0] for i in group], 95) == p["launch_p95_us"],
                "phase timing")
        for ms in (8, 50):
            require(sum(sends[i][3]-sends[i][0] <= ms*10**6 for i in done) ==
                    p[f"slot_ack_{ms}ms"], "deadline counts")
    return tags, sends, reads, paths


def interval(min_forward, min_reverse, drift):
    """Bounds on observer clock minus initiating clock at any sampled instant."""
    require(type(drift) is int and drift >= 0, "negative drift allowance")
    if min_forward is not None and min_reverse is not None:
        require(min_forward + min_reverse + drift >= 0, "inconsistent clocks or pair")
    return (None if min_reverse is None else -min_reverse-drift,
            None if min_forward is None else min_forward+drift)


def bounds(observed, lower, upper):
    """Observed oriented timestamp difference minus the oriented offset."""
    if observed is None:
        return None, None
    return max(0, observed-upper), None if lower is None else observed-lower


def events(reports, drift_ns=0):
    require(len(reports) == 2, "expected two endpoints")
    scope = reports[0]["scope"]
    require(scope in ROLES and all(r["scope"] == scope for r in reports), "scope mismatch")
    hint = reports[0].get("initial_hint")
    require(hint in (None, "one-public-socket") and
            all(r.get("initial_hint") == hint for r in reports), "connection mode mismatch")
    roles = ROLES[scope]
    sides = {r["role"]: r for r in reports}
    require(set(sides) == set(roles), "wrong endpoint roles")
    runs = {r["timeline"]["run"] for r in reports}
    require(len(runs) == 1 and all(isinstance(x, str) and len(x) == 16 and
            all(c in "0123456789abcdef" for c in x) for x in runs), "run mismatch")
    # Reuse accounting constraints. Never publish normalized names as physical hosts.
    pair([dict(sides[k], role=alias, scope="paired-iroh")
          for k, alias in zip(roles, ("mac", "win"))])
    parsed = [unpack(sides[k]) for k in roles]
    require(all(parsed[0][1][i][0] == parsed[1][1][i][0]
                for i in parsed[0][1].keys() & parsed[1][1].keys()),
            "different schedules")
    observations = [[], []]
    records = []
    for side, role in enumerate(roles):
        tags, sends, _, paths = parsed[side]
        reads = parsed[1-side][2]
        require(reads.keys() <= sends.keys(), "peer read an unsent slot")
        for i, tag in enumerate(tags):
            if i not in sends:
                continue
            due, start, end, ack = sends[i]
            read, reply, returned = reads.get(i, (None, None, None))
            forward = back = None
            if read is not None:
                forward = read-start
                observations[side].append(forward)
            if ack is not None:
                require(reply is not None, "ACK without peer read and reply")
                back = ack-reply
                observations[1-side].append(back)
            send_path, ack_path = paths.get(i, (None, None))
            records.append(dict(scope=scope, sender=role, hz=tag, seq=i, send_path=send_path,
                                ack_path=ack_path, launch_ns=start-due,
                                submit_ns=end-start, received=int(read is not None),
                                handle_ns=None if reply is None else reply-read,
                                reply_submit_ns=None if reply is None else returned-reply,
                                rtt_ns=None if ack is None else ack-start,
                                slot_ns=None if ack is None else ack-due,
                                forward=forward, back=back))
    minima = [min(values, default=None) for values in observations]
    offsets = [interval(minima[d], minima[1-d], drift_ns) for d in (0, 1)]
    for record in records:
        side = roles.index(record["sender"])
        f, b = record.pop("forward"), record.pop("back")
        record["out_lo_ns"], record["out_hi_ns"] = bounds(f, *offsets[side])
        record["back_lo_ns"], record["back_hi_ns"] = bounds(b, *offsets[1-side])
        yield record


def summarize(records):
    groups = {}
    for r in records:
        groups.setdefault((r["scope"], r["sender"], r["hz"]), []).append(r)
    for (scope, sender, hz), group in groups.items():
        acked = [r for r in group if r["rtt_ns"] is not None]
        received = sum(r["received"] for r in group)
        counts = dict(scope=scope, sender=sender, hz=hz, sent=len(group), received=received,
                      ack=len(acked), no_read=len(group)-received, no_ack=received-len(acked))
        for key in ("launch", "submit", "handle", "reply_submit", "rtt", "slot"):
            times = [r[key+"_ns"] for r in group if r[key+"_ns"] is not None]
            counts[key+"_p95_us"] = quantile(times, 95)
        for leg in ("out", "back"):
            for bound in ("lo", "hi"):
                key = leg+"_"+bound+"_ns"
                times = [r[key] for r in group if r[key] is not None]
                counts[leg+"_"+bound+"_max_ns"] = max(times, default=None)
        yield counts


def load(files):
    return [json.loads(line) for path in files
            for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", help="two records in one or two JSONL files")
    parser.add_argument("--drift-ns", type=int, default=0, help="offset range assumption")
    parser.add_argument("--detail", action="store_true", help="emit one row per pose")
    args = parser.parse_args()
    data = list(events(load(args.reports), args.drift_ns))
    if not args.detail:
        data = list(summarize(data))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(data[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
