"""Optional offline calendar search. Only the planner needs SciPy/HiGHS."""
from itertools import accumulate, product
from pathlib import Path
import json
import sys
import numpy as np
from scipy.optimize import milp, Bounds, LinearConstraint
from scipy.sparse import coo_matrix

sys.path.insert(0,str(Path(__file__).resolve().parent))
from port_calendar import CAP, PACKET, parts, jobs_in_windows


def solve(mode, reply, delay):
    head, tails = parts(mode, reply, delay)
    n = len(head)
    # At a millisecond boundary an unfinished tail may not fit another packet.
    # Use that conservative service lower bound even when the tail is empty.
    usable = [CAP-v-(PACKET-1) for v in head]
    base = list(accumulate(usable*3, initial=0))
    bounds = {}
    for jobs in tails:
        for start, end, demand in jobs_in_windows(n, jobs):
            cap = (base[end]-base[start]-demand)//PACKET
            key = start, end
            bounds[key] = min(bounds.get(key,cap),cap)
        cap = (base[n]-sum(j.work for j in jobs))//PACKET
        bounds[0,n] = min(bounds.get((0,n),cap), cap)
    # Variables F_0..F_n (cumulative friend slots) and z (rolling minimum).
    # Only F_n and z need be integral. With these fixed all arcs have
    # integral bounds and rounding every potential down preserves each arc.
    rows, cols, data, limits = [], [], [], []
    def add(i, j, cap, z=0):
        u, a = divmod(i,n)
        v, b = divmod(j,n)
        for index, c in ((a,-1),(b,1),(n,v-u),(n+1,z)):
            if c:
                rows.append(len(limits))
                cols.append(index)
                data.append(c)
        limits.append(cap)
    for t in range(n):
        add(t,t+1,usable[t]//PACKET)
        add(t+1,t,0)
        add(t+8-delay,t,0,1)
    for (i,j), cap in sorted(bounds.items()):
        add(i,j,cap)
    matrix = coo_matrix((data,(rows,cols)), shape=(len(limits),n+2)).tocsc()
    result = milp(c=[0]*(n+1)+[-1], integrality=[0]*n+[1,1],
                  bounds=Bounds(0,[0]+[np.inf]*(n+1)),
                  constraints=LinearConstraint(matrix,-np.inf,limits),
                  options=dict(mip_rel_gap=0.0))
    if not result.success:
        raise RuntimeError(result.message)
    values = np.floor(result.x+1e-5).astype(np.int64)
    if values[0] != 0 or np.any(matrix @ values > limits):
        raise ArithmeticError("rounding invalid")
    schedule = np.diff(values[:-1]).tolist()
    return dict(mode=mode, reply=reply, delay=delay, k=int(values[-1])-1, slots=schedule)


if __name__ == "__main__":
    for args in product(("T","D"), (6,64), (0,1)):
        record = solve(*args)
        print(json.dumps(record,separators=(",",":")),flush=True)
        print(args,record["k"],sum(record["slots"]), file=sys.stderr,flush=True)
