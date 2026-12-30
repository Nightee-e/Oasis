"""Assign simultaneous transmission slots to directed region pairs."""
from pathlib import Path
from runpy import run_path

rr = run_path(str(Path(__file__).with_name("regional_routes.py")))
layout = rr["Layout"]("dual")
SIZE = rr["SIZE"]


def tree_colour(child, lane):
    """Return (hop, colour) for the cross-region edge into child, else None.

    Reversing a matching for replies or feedback leaves every colour valid.
    The tail namespace (hops 8..10) is local to one ten-region group.
    """
    parent = layout.parent(child, lane)
    r, slot = divmod(child, SIZE)
    if parent is None or parent//SIZE == r:
        return None
    pos = layout._slot(r, slot, lane)
    h = layout.depth(child,lane)
    if h <= 6:
        return h, r%10
    if r < rr["EARLY"]:
        if h == 7:
            return h, pos-1 + (pos-1 >= r%10)
        group = rr["_early_group"](r)[0]
    else:
        group = r//10
    scale = 10**(h-7)
    rank = pos - (1 if lane else 5 + group%2)*scale
    if h == 7:
        # The other outgoing edge from this source enters the early group.
        early, branch = rr["_early_link"](group)
        target = rr["_early_region"](early,(parent//SIZE % 10-lane)%10)
        reserved = branch-1 + (branch-1 >= target%10)
        # Avoid both the source's reserved colour and the receiver's first arrival.
        for used in sorted({reserved,r%10}):
            rank += rank >= used
    return h, rank


def colour_friends(edges, k):
    """Precompute one colour per directed flow, including parallel edges.

    Alternating paths may change earlier choices. Use this offline only, before
    calendars start or during a coordinated change. No live distributed commits.
    """
    if type(k) is not int or k < 0:
        raise ValueError("negative degree")
    sides = ({},{})
    result = []
    pairs = list(edges)
    for index, (u,v) in enumerate(pairs):
        if u == v:
            raise ValueError("local flow")
        src, dst = sides[0].setdefault(u,{}), sides[1].setdefault(v,{})
        if max(len(src),len(dst)) >= k:
            raise ValueError("degree exceeds capacity")
        a = next(c for c in range(k) if c not in src)
        if a in dst:
            b = next(c for c in range(k) if c not in dst)
            # From receiver v, take a, b, a, b ... . Sender u cannot occur
            # on the path since entering any sender would require colour a.
            node, side, colour, chain = v, 1, a, []
            while colour in sides[side][node]:
                j = sides[side][node][colour]
                left, right = pairs[j]
                del sides[0][left][colour], sides[1][right][colour]
                colour = a if colour == b else b
                chain.append((j,colour))
                side = 1-side
                node = pairs[j][side]
            for j,c in chain:
                left, right = pairs[j]
                sides[0][left][c] = sides[1][right][c] = j
                result[j] = c
        src[a] = dst[a] = index
        result.append(a)
    return result


def check_group(regions):
    """Inspect all actual child slots in a ten-region group."""
    sent, received = set(), set()
    for lane in (0,1):
        for r in regions:
            for child in range(r*SIZE, (r+1)*SIZE):
                pair = tree_colour(child,lane)
                if pair is None:
                    continue
                h,c = pair
                parent_region = layout.parent(child,lane)//SIZE
                group = rr["_early_group"](r)[0] if r < rr["EARLY"] else r//10
                branches = 5-((group%2) ^ lane)
                cap = 10 if h < 8 else branches*10**(h-7)
                tx, rx = (lane,max(h,7),c,parent_region), (lane,max(h,7),c,r)
                if not 0 <= c < cap or tx in sent or rx in received:
                    raise ValueError((child,lane,tx,rx))
                sent.add(tx)
                received.add(rx)
    return len(sent)


def check_head():
    """Exhaust all first arrivals and all seventh-hop positions, in both directions."""
    # One mask per port and direction. A region has only one head depth.
    from array import array
    for lane in (0,1):
        tx = array("H",[0])*rr["REGIONS"]
        rx = array("H",[0])*rr["REGIONS"]
        count = 0
        for r in range(rr["REGIONS"]):
            for pos in range(10):
                child = layout._node(r,pos,lane)
                pair = tree_colour(child,lane)
                if pair is None:
                    continue
                h,c = pair
                src = layout.parent(child,lane)//SIZE
                bit = 1 << c
                if not 0 <= c < 10 or tx[src]&bit or rx[r]&bit:
                    raise ValueError((child,lane,h,c))
                tx[src] |= bit
                rx[r] |= bit
                count += 1
        if count != 5_949_999:
            raise ValueError((lane,count))
        print("head",lane,count,flush=True)


if __name__ == "__main__":
    check_head()
    for g in (0,1,9999,10000,10001):
        regions = [rr["_early_region"](g,j) if g < 10000 else g*10+j for j in range(10)]
        print(g,check_group(regions))
