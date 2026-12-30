"""Fixed-width, stable groups. Bounds on the number of compatible peer classes."""
from math import log2
from pathlib import Path
from runpy import run_path

N = 10_000
ROOT = Path(__file__).resolve().parent
s = run_path(str(ROOT/"sample_cuts.py"))
MODELS = [(60,0),(60,1),(90,0)]
HEADERS = (40,64,100,200)
G_MAX = (1200-12)//16


def minimum_bits():
    # One encoder symbol covers at most 2,001 integer micrometres per axis.
    volume = (64_000_000**3)*(4_000_001**6)
    return log2(volume)-9*log2(2001)


def groups(n, d, g):
    """Worst number of groups for n slots and at most d compatible classes."""
    if not all(type(x) is int for x in (n,d,g)) or not (1 <= d <= n and 1 <= g <= G_MAX):
        raise ValueError("invalid class count or group size")
    return d+(n-d)//g


def threshold(n, g, quota):
    if quota >= n:
        return n
    if g == 1:
        return 0
    # d + floor((n-d)/g) <= quota iff d*(g-1) < g*(quota+1)-n
    return max(0,(g*(quota+1)-n-1)//(g-1))


def upper(hz, j, size):
    """Actual region 2, D, 64-byte replies, 1 Gbit/s, whole-packet windows."""
    if hz not in (60,90) or j not in (0,1) or type(size) is not int or size <= 0:
        raise ValueError("undefined scenario")
    if hz == 60:
        return 2*(132760//size) if j else 820520//(2*size)
    return (132760 if j else 257760)//size


def options(hz,j,header):
    """Sort by greatest guaranteed d, then largest group in a tie."""
    for g in range(1,G_MAX+1):
        size = header+g*16
        k = upper(hz,j,size)
        yield threshold(N,g,k),g,k,size


def best(hz,j,header):
    return max(options(hz,j,header),key=lambda x:(x[0],x[1]))


def rows():
    for header in HEADERS:
        for hz,j in MODELS:
            d,g,b,size = best(hz,j,header)
            k,q = s["phases"](64,j,size=size,hz=hz)
            if (not d or k != b or sum(q) != k or min(q) < 0 or groups(N,d,g)>k
                    or groups(N,d+1,g)<=k):
                raise ValueError((header,hz,j,g,b,k))
            yield [header,hz,j,d,g,k,*q]


if __name__ == "__main__":
    for record in rows():
        print(",".join(map(str,record)),flush=True)
