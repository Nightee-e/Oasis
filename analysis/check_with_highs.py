"""Optional offline comparison with SciPy/HiGHS. No runtime dependencies for Oasis."""
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path
from random import Random

from scipy.optimize import Bounds, LinearConstraint, milp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research" / "visibility"))
from mutual import mutual
from test_mutual import valid


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O; checks require assertions")
    rng = Random(42)
    results = Counter()
    for n in range(5, 10):
        for _ in range(100):
            edges = rng.sample(list(combinations(range(n), 2)), n + 2)
            required = set(edges[:rng.randrange(3)])
            upper = [rng.randint(1, 3) for _ in range(n)]
            lower = [rng.randint(0, min(1, v)) for v in upper]
            args = lower, upper, set(edges), required
            witness = mutual(*args)
            # One binary variable per eligible pair, no matching reduction.
            matrix = [[int(i in pair) for pair in edges] for i in range(n)]
            solution = milp([0]*len(edges), integrality=1,
                            bounds=Bounds([int(e in required) for e in edges], 1),
                            constraints=LinearConstraint(matrix, lower, upper))
            assert solution.status in (0, 2), solution.message
            assert (witness is not None) == solution.success, args
            if solution.success:
                pairs = {e for e, x in zip(edges, solution.x) if x > .5}
                assert valid(witness, *args) and valid(pairs, *args)
            results[solution.success] += 1
    print("HiGHS and mutual agree. Feasible:", results[True], "infeasible:", results[False])
