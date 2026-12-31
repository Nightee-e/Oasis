"""Optional NetworkX cross-check for the cyclic matching bound on small graphs."""
from collections import Counter
from itertools import product
from random import Random

import networkx as nx

from pair_cuts import worst


def matching(left,right,g,shared=()):
    """shared records are (side, region IDs, slots) for disjoint access links."""
    graph = nx.DiGraph()
    terminals = {0:"s", 1:"t"}
    access = {}
    for k,(side,regions,slots) in enumerate(shared):
        u,v = terminals[side],("link",k)
        graph.add_edge(*((v,u) if side else (u,v)),capacity=slots)
        for i in regions:
            if (side,i) in access:
                raise ValueError("overlapping links")
            access[side,i] = v
    for side,caps in enumerate((left,right)):
        for i,c in enumerate(caps):
            u,v = access.get((side,i),terminals[side]),(side,i)
            graph.add_edge(*((v,u) if side else (u,v)),capacity=c)
    for i in range(len(left)):
        for offset in range(g):
            graph.add_edge((0,i),(1,(i+offset)%len(right)),capacity=1)
    value,flow = nx.maximum_flow(graph,"s","t")
    pairs = {(i,j) for i in range(len(left)) for (_,j),v in flow[0,i].items() if v}
    assert len(pairs)==value and all((j-i)%len(right)<g for i,j in pairs)
    uses = [Counter(pair[s] for pair in pairs) for s in (0,1)]
    for side,caps in enumerate((left,right)):
        assert all(uses[side][i]<=cap for i,cap in enumerate(caps))
    for side,regions,slots in shared:
        assert sum(uses[side][i] for i in regions)<=slots
    return value


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    counts = Counter()
    for h in range(1,4):
        for g in range(1,h+1):
            minima = {}
            for left,right in product(product(range(g+1),repeat=h),repeat=2):
                key = tuple(sorted(left)),tuple(sorted(right))
                minima[key] = min(minima.get(key,h*g),matching(left,right,g))
                counts["placements"] += 1
            for (left,right),value in minima.items():
                assert worst(left,right,g)[0]==value
                counts["multisets"] += 1

    rng = Random(8241287049)
    for _ in range(250):
        h = rng.randrange(4,35)
        g = rng.randrange(1,h+1)
        a,b = [[rng.randrange(g+1) for _ in range(h)] for _ in range(2)]
        bound,x,m = worst(a,b,g)
        assert matching(a,b,g)>=bound
        degrees = [sum((j-i)%h<g for i in range(x)) for j in range(h)]
        # Assign largest quotas to the m smallest degrees at the witness cut.
        for j,v in zip(sorted(range(h),key=degrees.__getitem__),sorted(b,reverse=True)):
            b[j] = v
        assert matching(sorted(a,reverse=True),b,g)==bound
        counts["recovered witness"] += 1

    caps = (2,2,0,0)
    assert matching(caps,caps,4)==4
    assert matching(caps,caps,4,[(0,(0,1),2)])==2
    print("NetworkX",nx.__version__,dict(counts),"shared link 4 -> 2")
