"""One 90 Hz unicast per port occupant. Exact integer rate and action size."""
from fractions import Fraction
from itertools import product
from pathlib import Path
from runpy import run_path

solver = run_path(str(Path(__file__).with_name("sample_cuts.py")))
K = 10_000


def cuts(reply, delay):
    """Continuous lower/upper witnesses on region 2, in ninths of one ms."""
    n,jobs = solver["setup"]("D",reply,delay)
    def required(a,b):
        return sum(j.work for j in jobs for lap in (0,n)
                   if a <= 9*(lap+j.release) and 9*(lap+j.deadline) <= b)
    if reply == 6:
        # Extend the window to cover exactly eight sample periods.
        a = 9*(450+delay)
        b = a+800+9*(8-delay)
        c,d = a,9*570
    else:
        a,b = (9*475,9*545) if delay == 0 else (9,9*20)
        c,d = 9*delay,9*20
    periods = lambda span: (span-9*(8-delay))//100
    rate = Fraction(9*(required(a,b)+K*48*periods(b-a)),(b-a)*125)
    size = Fraction((d-c)*125000-9*required(c,d),9*K*periods(d-c))
    return rate,size


def lines():
    for fee,j in product((64,6),(0,1)):
        rate,size = cuts(fee,j)
        for speed,charge in ((-(-rate//1),48),(1000,int(size))):
            spread = (fee,charge) == (6,48)
            k,q = solver["phases"](fee,j,rate=speed,size=charge,hz=90,spread=spread)
            if sum(q) != k or min(q) < 0 or k < K:
                raise ValueError((fee,j,speed,charge,k))
            for i in range(len(q)):
                skip = min(k-K,q[i])
                q[i] -= skip
                k -= skip
            yield ",".join(map(str,[fee,j,speed,charge,int(spread),*q]))


if __name__ == "__main__":
    print(*lines(),sep="\n")
