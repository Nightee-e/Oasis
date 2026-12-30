"""Independent phase enumeration and decision-table audit of a paired trace."""
import argparse
import json
from pathlib import Path
import runpy

root = Path(__file__).resolve().parent
offline = runpy.run_path(str(root/"test_deadline_preview.py"))
reference = runpy.run_path(str(root/"test_frame_phase.py"))["reference"]
paired = runpy.run_path(str(root/"preview_udp.py"))
P, D, require = paired["P"], paired["D"], paired["require"]


def audit(path):
    tables = {rate: offline["independent_values"](plan, True)
              for rate, plan in paired["live"]["plans"].items()}
    rows = list(paired["check"](path))
    decisions = comparisons = frames = 0
    for line, result in zip(path.read_text(encoding="utf-8").splitlines(), rows):
        raw = json.loads(line)
        rate = raw["rate"]
        plan = paired["live"]["plans"][rate]
        # Reconstruct reads directly from both lists of destination timestamps.
        reads = {}
        for g, lanes in enumerate(raw["hops"][paired["live"]["WARM"]:]):
            on_time = [dt for lane in lanes if lane for dt, _ in lane[3] if dt <= D]
            if on_time:
                reads[g] = g*P + min(on_time)
        active = {0, 1}
        for g, (at, bit, alarm) in enumerate(raw["decisions"]):
            require(at > g*P+D, "premature decision")
            require(bit == (g+1 in reads and reads[g+1] <= g*P+D), "preview mismatch")
            if g not in reads:
                active.difference_update(plan.routes(g, 0))
            elif active:
                ticks = tables[rate][g % plan.length, frozenset(active), bool(bit)]
                require(alarm == g*P+D+(ticks+plan.scale-1)//plan.scale, "target mismatch")
                comparisons += 1
            decisions += 1
        for stream, name in (("batches", "latest"), ("preview", "preview")):
            times = [t for t, ids in raw[stream] for _ in ids]
            for key, expected in reference(times, 90).items():
                require(result[name]["frames"][key] == expected, "frame mismatch")
            frames += 1
    return dict(trials=len(rows), decisions=decisions, table_matches=comparisons, streams=frames)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    print(json.dumps(audit(parser.parse_args().trace)))
