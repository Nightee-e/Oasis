"""Read the local Rust test transcript. Only write aggregate counters."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage_envelope import audit, report
from test_handoff import delays, generations, timely


def summarize(r, rows):
    cap = r["kib"][2]
    result = report(rows, cap)
    if result["first"]["charged_bytes"] != r["samples"][-1][1][2] - r["samples"][0][1][2]:
        raise ValueError("meter and wire totals differ")
    result.update(mode=r["mode"], switch=r["switch"], c=cap,
                  pose_late=[140-timely(delays(r,s),8000) for s in range(6)],
                  stage_ok=[timely(generations(r,s).values(),50000) for s in (0,1)])
    if r["switch"] == "Split":
        result["mute_ok"] = [[timely(generations(r,s,mute=edge).values(),50000)
                              for s in (0,1)] for edge in (3,4)]
    if cap == 112:
        trace = sorted([(a,n) for a,_,n in rows], key=lambda x:x[0])
        result["replay"] = [audit(trace,k) for k in (56,66 if r["mode"] == "T" else 76)]
    return result


def summaries(lines):
    pending = None
    for line in lines:
        if line.startswith("meter "):
            if pending is not None:
                raise ValueError("missing application result")
            pending = json.loads(line[6:])
        elif line.startswith("{"):
            if pending is None:
                raise ValueError("missing meter result")
            yield summarize(json.loads(line), pending)
            pending = None
    if pending is not None:
        raise ValueError("incomplete trace")


if __name__ == "__main__":
    for row in summaries(sys.stdin):
        print(json.dumps(row, separators=(",",":")))
