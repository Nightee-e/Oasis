"""Rebuild the two eligible gate lists. Only zero-lag changes need a side table."""
from itertools import groupby
from pathlib import Path
from runpy import run_path
from struct import iter_unpack
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
joint = run_path(str(HERE.parent/"research/visibility/joint_input.py"))
check = joint["check"]
_, _, phase, carry = joint["pattern"](90, 3)


def difference(raw, trial, lag):
    path = raw/f"{trial}-90-2.bin"
    check(bytearray(joint["capture"](path, phase)) == lag, "source mismatch")
    rows = iter_unpack("<QQQ", path.read_bytes())
    for i, (_, _, seen) in enumerate(rows):
        nominal = i//1250*100 + phase[i%1250]
        early = min(63, max(0, (seen*9-8000000+999999)//1000000-nominal)) if seen else 64
        expected = lag[i] + (0 < lag[i] < 63)
        check(early == expected or (lag[i] == 0 and early == 1), "unexpected shift")
        if early != expected:
            yield i


def main(out, raw=None):
    with TemporaryDirectory() as tmp, ZipFile(HERE/"windows-gates.zip") as archive:
        source = Path(tmp)/"gate-two.csv"
        source.write_bytes(archive.read(source.name))
        joint["inputs"](source, out)
    (out/"carry.txt").write_text(" ".join(map(str, carry)), encoding="ascii")
    data = [(out/f"lag-1-{t}.bin").read_bytes() for t in range(4)]
    diff = HERE/"early-gates.csv"
    if raw:
        with diff.open("x", encoding="ascii", newline="\n") as f:
            print("trial,first,count", file=f)
            for t, lag in enumerate(data):
                indices = enumerate(difference(raw, t, lag))
                for _, run in groupby(indices, lambda kv: kv[1]-kv[0]):
                    first = next(run)[1]
                    print(t, first, 1+sum(1 for _ in run), sep=",", file=f)
    early = [bytearray(x+(0 < x < 63) for x in lag) for lag in data]
    for row in diff.read_text(encoding="ascii").splitlines()[1:]:
        t, start, n = map(int, row.split(","))
        check(0 <= t < 4 and n > 0 and 0 <= start <= len(early[t])-n, "range")
        check(early[t][start:start+n] == bytes(n), "overlap or nonzero")
        early[t][start:start+n] = bytes([1])*n
    for t, buf in enumerate(early):
        (out/f"early-{t}.bin").write_bytes(buf)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
