"""Admission beside immutable reservations. Integer nanoseconds, no sockets."""
from dataclasses import dataclass
from typing import NamedTuple, Tuple


class Slot(NamedTuple):
    at: int
    size: int


@dataclass(frozen=True)
class Calendar:
    fixed: Tuple[Slot, ...]
    due: Tuple[int, ...]
    period: int
    burst: int

    @classmethod
    def build(cls, fixed, period, burst):
        fixed = tuple(Slot(*item) for item in fixed)
        if period <= 0 or burst <= 0:
            raise ValueError("invalid bucket")
        if any(at < 0 or n <= 0 or n > burst for at, n in fixed):
            raise ValueError("invalid reservation")
        if any(a.at > b.at for a, b in zip(fixed, fixed[1:])):
            raise ValueError("reservation order")
        # Latest pre-event virtual completion compatible with all remaining slots.
        due = [0]*len(fixed)
        for i in reversed(range(len(fixed))):
            at, n = fixed[i]
            bound = at+period*burst
            if i+1 < len(fixed):
                bound = min(bound, due[i+1])
            due[i] = bound-period*n
            if due[i] < at:
                raise ValueError("fixed reservations conflict")
        return cls(fixed, tuple(due), period, burst)


class Gate:
    """Online admission in submission order. Rejection does not consume credit."""
    def __init__(self, calendar, *, initial_debt=0):
        # Virtual time still owed at the beginning of this reservation horizon.
        if (type(initial_debt) is not int or
                not 0 <= initial_debt <= calendar.burst * calendar.period or
                (calendar.due and initial_debt > calendar.due[0])):
            raise ValueError("initial debt conflicts with reservations")
        self.calendar = calendar
        self.index = self.last = 0
        self.finish = initial_debt

    def place(self, release, deadline, size):
        c = self.calendar
        if release < 0 or size <= 0 or size > c.burst:
            raise ValueError("invalid job")
        i, finish, last = self.index, self.finish, self.last
        while True:
            at = max(last, release, finish-(c.burst-size)*c.period)
            if at > deadline:
                return None
            new = max(finish, at)+size*c.period
            if i == len(c.fixed) or (at < c.fixed[i].at and new <= c.due[i]):
                self.index, self.finish, self.last = i, new, at
                return at
            last, n = c.fixed[i]
            finish = max(last, finish)+n*c.period
            i += 1
