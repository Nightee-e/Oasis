"""Cross-check the compiled next-action cursor against every mathematical branch."""
import csv
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import relay_program as p


class Dispatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = list(p.tables())

    def test_csv(self):
        output = io.StringIO()
        rows = list(p.sizes())
        writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        self.assertEqual(output.getvalue(), (HERE / "relay-program.csv").read_text("ascii"))
        self.assertEqual(sum(len(t[2]) for t in self.cases), 7014)

    def test_minimal_suffix_nodes(self):
        for _, branches, table in self.cases:
            suffixes = set()
            for normal_or_fault, branch in zip(p.g.faults(), branches):
                when = (normal_or_fault[0]+4)*p.g.STEP if normal_or_fault else 0
                tail = tuple(x for x in branch if x[0] >= when)
                suffixes.update(tail[i:] for i in range(len(tail)))
            self.assertEqual(len(table), 82+8*len(suffixes))

    @unittest.skipUnless(shutil.which("rustc"), "install rustc for cross-language replay")
    def test_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / ("trace.exe" if sys.platform == "win32" else "trace")
            subprocess.run(["rustc", "--edition=2021", "-Dwarnings", HERE / "relay_trace.rs",
                            "-o", exe], check=True)
            for row, branches, table in self.cases:
                trace = subprocess.run([exe], input=table, capture_output=True, check=True)
                lines = [tuple(map(int, line.split())) for line in trace.stdout.splitlines()]
                self.assertEqual(lines[0], (row["target"], row["min_Bps"],
                                             row["initial_debt_ns"], 4))
                expected = [(i, *item) for i, branch in enumerate(branches) for item in branch]
                self.assertEqual(lines[1:], expected)
                for pos, gap in [(0, b"BAD!"), (16, b"\0\0"), (86, b"\xff"),
                                 (87, b"\x04"), (88, b"\0\x01")]:
                    bad = table[:pos]+gap+table[pos+len(gap):]
                    rejected = subprocess.run([exe], input=bad, capture_output=True)
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertNotIn(b"panicked", rejected.stderr)


if __name__ == "__main__":
    unittest.main()
