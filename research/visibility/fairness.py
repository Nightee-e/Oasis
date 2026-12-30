"""Exact max-min coverage followed by minimum copies and maximum utility.

The input is a small integer snapshot, never the whole global graph.
"""

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from typing import Optional, Union

from allocation import Optimum, Shortfall, solve, verify


@dataclass(frozen=True)
class Coverage:
    ratio: Optional[Fraction]  # None: minimum commitments cannot be met
    allocation: Union[Optimum, Shortfall]
    next_cut: Optional[Shortfall]


def _levels(upload, minimum, target, value, pinned):
    if minimum.keys() != target.keys() or not target:
        raise ValueError("expected one minimum and one target per requester")
    forced = Counter(r for s, r in pinned)
    if not pinned <= value.keys() or any(s not in upload or r not in target for s, r in pinned):
        raise ValueError("required link unavailable")
    floor = {}
    levels = {Fraction(0)}
    for r, k in target.items():
        if type(k) is not int or k <= 0 or type(minimum[r]) is not int or not 0 <= minimum[r] <= k:
            raise ValueError("expected 0 <= minimum <= positive target")
        floor[r] = max(minimum[r], forced[r])
        if floor[r] > k:
            raise ValueError("required links exceed target")
        levels.update(Fraction(i, k) for i in range(floor[r], k + 1))
    return floor, sorted(levels)


def _quota(floor, target, level):
    a, b = level.numerator, level.denominator
    return {r: max(floor[r], (k * a + b - 1) // b) for r, k in target.items()}


def fair(upload, minimum, target, value, pinned=frozenset()):
    floor, levels = _levels(upload, minimum, target, value, pinned)

    def at(i):
        return solve(upload, _quota(floor, target, levels[i]), value, pinned)

    first = at(0)
    if isinstance(first, Shortfall):
        return Coverage(None, first, None)
    lo, hi = 0, len(levels)
    while hi > lo + 1:
        mid = (lo + hi) // 2
        if isinstance(at(mid), Shortfall):
            hi = mid
        else:
            lo = mid
    return Coverage(levels[lo], at(lo), at(hi) if hi < len(levels) else None)


def verify_fair(result, upload, minimum, target, value, pinned=frozenset()):
    """Verify the claimed ratio using just primal/dual data and one cut."""
    floor, levels = _levels(upload, minimum, target, value, pinned)
    if result.ratio is None:
        return (isinstance(result.allocation, Shortfall) and result.next_cut is None
                and verify(result.allocation, upload, floor, value, pinned))
    if result.ratio not in levels or not isinstance(result.allocation, Optimum):
        return False
    q = _quota(floor, target, result.ratio)
    if not verify(result.allocation, upload, q, value, pinned):
        return False
    if result.ratio == 1:
        return result.next_cut is None
    next_q = _quota(floor, target, levels[levels.index(result.ratio) + 1])
    return (isinstance(result.next_cut, Shortfall)
            and verify(result.next_cut, upload, next_q, value, pinned))
