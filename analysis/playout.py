"""Recompute both twin UDP traces and test the Mac release floor on Windows."""
import json
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAC = HERE.parent / "research" / "visibility"
P, D, MAC_FLOOR = 25_000_000, 50_000_000, 10_215_083


def play(first, generated, floor):
    # At equal release times keep the recorded read order. Never roll back.
    horizon = (len(generated) - 1) * P + D
    releases = sorted((i*P + max(floor, d), order, i)
                      for i, (d, order) in first.items() if d <= D)
    times, ids = [], []
    for t, _, i in releases:
        if not ids or i > ids[-1]:
            times.append(t)
            ids.append(i)
    gaps = [b-a for a, b in zip(times, times[1:])]
    ages = [end-i*P-generated[i] for end, i in zip(times[1:]+[horizon], ids)]
    return dict(count=len(ids), gap=max(gaps, default=None), over=sum(g > 2*P for g in gaps),
                head=times[0] if times else horizon, tail=horizon-times[-1] if times else horizon,
                peak=max(ages, default=None), wait=sum(max(0, floor-first[i][0]) for i in ids))


def minimum(first):
    ids = sorted(first)
    if any(d >= P for d, _ in first.values()) or any(j-i > 2 for i, j in zip(ids, ids[1:])):
        raise ValueError("ordered single-stop formula not applicable")
    return max(((first[j][0], i, j) for i, j in zip(ids, ids[1:])
                if j-i == 2 and first[j][0] > first[i][0]), default=(0, None, None))


def check(path):
    udp = runpy.run_path(str(MAC / "twin_udp.py"))
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 20
    stops = []
    for line, trial in zip(lines, udp["plan"]()):
        r = json.loads(line)
        assert (r["version"], r["first"], r["case"], r["mode"]) == (1, *trial)
        s = udp["score"](*trial, r["generated"], r["hops"])
        gen = r["generated"][8:]
        first = {}
        for i, lanes in enumerate(r["hops"][8:]):
            copies = [tuple(c) for lane in lanes if lane for c in lane[3]]
            if copies:
                first[i] = min(copies)
        ok = {i for i, (d, _) in first.items() if d <= D}
        missed = sum(not ({i, i+1} & ok) for i in range(79))
        assert (len(ok), missed) == (s["on_time"], s["missed_pairs"])
        v = play(first, gen, D if r["mode"] == "dual" else 0)
        assert (v["count"], v["gap"], v["head"], v["tail"], v["peak"]) == (
            s["applications"], s["max_update_gap_ns"], s["head_ns"], s["tail_ns"],
            s["peak_actual_age_ns"])
        if r["case"] == "common":
            assert missed == 15 and not s["service_ok"]
        if r["mode"] == "alternate" and r["case"] in ("stop_A", "stop_B"):
            assert len(ok) == 72 and missed == 0
            stops.append((str(r["first"]+1)+r["case"][-1], first, gen))

    print(path.name, "trial, floor, gap, intervals over 50 ms, head, tail, peak, mean wait (ns)")
    for name, data, gen in stops:
        for b in (0, MAC_FLOOR):
            print(name, metrics(b, [play(data, gen, b)]))
    best = max(minimum(data)[0] for _, data, _ in stops)
    for name, data, gen in stops:
        b, i, j = minimum(data)
        assert play(data, gen, b)["gap"] <= 2*P
        assert not b or play(data, gen, b-1)["gap"] == 2*P+1
        print(name, "minimum", b, i, j)
    for b in sorted({0, MAC_FLOOR, best, P, D}):
        print("all", metrics(b, [play(data, gen, b) for _, data, gen in stops]))
    return best


def metrics(b, rows):
    return (b, max(r["gap"] for r in rows), sum(r["over"] for r in rows),
            *(max(r[k] for r in rows) for k in ("head", "tail", "peak")),
            round(sum(r["wait"] for r in rows)/sum(r["count"] for r in rows)))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    assert check(MAC / "twin-mac.jsonl") == MAC_FLOOR
    check(HERE / "twin-windows.jsonl")
