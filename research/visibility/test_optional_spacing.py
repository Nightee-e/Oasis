"""Compare periodic bounds to explicit short schedules and full-size traces."""
import csv
from itertools import combinations
from pathlib import Path
from random import Random
import sys
import unittest

import optional_spacing as m


def replay(rows, step, period, delay):
    # Every contiguous interval ending at a release can force a lower bound.
    if len(rows)*(step+delay)>period:
        return None
    times = []
    for k,r in enumerate(rows):
        t = max(rows[k-j].lo+delay+j*(step+delay)-(period if j>k else 0)
                for j in range(len(rows)))
        if t>min(r.hi,r.due):
            return None
        times.append(t)
    return times


def check_caps(case,rows,spacing,period,delay):
    caps = m.limits(rows,spacing,period,delay)
    base = [r for r in rows if not r.optional]
    stamps = dict(zip((r.position for r in base),m.forward(base,spacing,period,delay)))
    for i,r in enumerate(rows):
        if not r.optional:
            continue
        # Scan forward from a single forced release and no competing extras.
        # Once a required release rejoins its baseline, all later ones agree.
        def failures(t):
            delay_next = gate_next = due_next = gate_any = due_any = False
            first = True
            for k in range(i+1,i+len(rows)+1):
                x = rows[k%len(rows)]
                if x.optional:
                    continue
                offset = period if k>=len(rows) else 0
                t = max(x.lo+offset,t+spacing)+delay
                gate_any |= t>x.hi+offset
                due_any |= t>x.due+offset
                if first:
                    delay_next = t>stamps[x.position]+offset
                    gate_next,due_next = gate_any,due_any
                    first = False
                if t<=stamps[x.position]+offset:
                    break
            return delay_next,gate_next,due_next,gate_any,gate_any or due_any
        for k,cap in enumerate(caps[r.position]):
            case.assertLessEqual(cap,min(r.hi,r.due))
            case.assertFalse(failures(cap)[k])
            if cap<min(r.hi,r.due):
                case.assertTrue(failures(cap+1)[k])


class ClockTests(unittest.TestCase):
    def test_random_rings(self):
        rng = Random(509)
        tested = 0
        for _ in range(500):
            p = rng.randrange(9,52)
            s = rng.randrange(1,5)
            rows = [m.Slot(i,i!=1 and bool(rng.randrange(2)),x,x+rng.randrange(10),
                           x+rng.randrange(16))
                    for i,x in enumerate(sorted(rng.sample(range(p),rng.randrange(2,9))))]
            base = [r for r in rows if not r.optional]
            for seq in (base,rows):
                top = -1
                for d in range(11):
                    expected = replay(seq,s,p,d)
                    self.assertEqual(m.forward(seq,s,p,d),expected)
                    if expected is None:
                        break
                    top = d
                self.assertEqual(m.tolerance(seq,s,p),top)
                if top>=0:
                    self.assertGreater(m.witness(seq,s,p,top)[3],0)
            if replay(base,s,p,0):
                tested += 1
                delay = rng.randint(0,m.tolerance(base,s,p))
                check_caps(self,rows,s,p,delay)
                try:
                    chosen,_ = m.screen(rows,s,p,delay)
                except ValueError:
                    continue
                opt = [r for r in rows if r.optional]
                for n in range(len(chosen)-len(base)+1,len(opt)+1):
                    for extra in combinations(opt,n):
                        seq = [r for r in rows if not r.optional or r in extra]
                        self.assertIsNone(replay(seq,s,p,delay))
        self.assertGreater(tested,200)

    def test_wrap_and_overload(self):
        rows = [m.Slot(0,False,1,4,2),m.Slot(1,True,9,16,16)]
        self.assertEqual(m.limits(rows,3,10)[1][-1],9)
        self.assertIsNone(m.forward(rows,3,10,3))
        with self.assertRaises(ValueError):
            m.limits(rows,3,10,2)

    def test_competition(self):
        rows = [m.Slot(0,False,0,0,0),m.Slot(1,True,3,3,3),m.Slot(2,True,4,4,4)]
        with self.assertRaises(ValueError):
            m.screen(rows,3,10,0)

    def test_integral_edges(self):
        self.assertEqual(m.SPACING,4769)
        for start in range(0,m.NS,1000):
            x = (start+m.FEE)*m.BYTE
            lo,hi = -(-x//m.NS),(x+m.B*m.BYTE-1)//m.NS
            for t in (lo-1,lo,hi,hi+1):
                self.assertEqual(lo<=t<=hi,x<=t*m.NS<x+m.B*m.BYTE)


def verify(root):
    case = unittest.TestCase()
    with (m.HERE/"optional-spacing.csv").open(newline="") as f:
        case.assertEqual(list(csv.reader(f)),[m.HEADER]+[list(map(str,r)) for r in m.report(root)])
    for gate in ("early","original"):
        rows = [r for r,_ in m.load(root,gate)]
        required = [r for r in rows if not r.optional]
        check_caps(case,rows,m.SPACING,m.PERIOD,0)
        check_caps(case,rows,m.SPACING,m.PERIOD,m.tolerance(required,m.SPACING,m.PERIOD))
    print("all caps and one-nanosecond counterexamples verified")


def verify_repair(src,dest):
    case = unittest.TestCase()
    for gate in ("early","original"):
        name = gate+"-rotated.bin"
        initial = (src/name).read_bytes()
        final = (dest/name).read_bytes()
        at = m.m["s"]["at"]
        changed = [i for i in range(m.m["N"]) if at(initial,i)!=at(final,i)]
        case.assertEqual(changed,[62098,62099] if gate=="original" else [])
        rows = [r for r,_ in m.load(dest,gate)]
        with (dest/(gate+"-caps.csv")).open(newline="") as f:
            saved = [tuple(map(int,r)) for r in list(csv.reader(f))[1:]]
        caps = m.limits(rows,m.SPACING,m.PERIOD,192)
        case.assertEqual(saved,[(r.position,at(final,r.position),r.lo,r.hi,caps[r.position][-1])
                                for r in rows if r.optional])
        check_caps(case,rows,m.SPACING,m.PERIOD,192)
        # Start at an explicit period boundary and use absolute clock units.
        # This also exercises caps with an arbitrary nonrepeating mask.
        rng = Random(399)
        for accept in (True,False):
            prev = 0
            for lap in range(3):
                for r in rows:
                    if r.optional and not accept and rng.randrange(2):
                        continue
                    offset = lap*m.PERIOD
                    t = max(offset+r.lo,prev+m.SPACING)+192
                    limit = caps[r.position][-1] if r.optional else min(r.hi,r.due)
                    case.assertLessEqual(t,offset+limit)
                    prev = t
    print("repaired entries, deadlines and optional caps verified")


if __name__=="__main__":
    if len(sys.argv)==3 and all(Path(p).is_dir() for p in sys.argv[1:]):
        verify_repair(*map(Path,sys.argv[1:]))
    elif len(sys.argv)==2 and Path(sys.argv[1]).is_dir():
        verify(Path(sys.argv[1]))
    else:
        unittest.main()
