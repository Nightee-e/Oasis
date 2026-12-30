"""Local arithmetic for the fixed one-million-region model in shared-risk.md.

No node directory, sockets or discovery. A number is an assigned slot, not
proof that the device, its network, or even a suitable occupant exists.
"""
import argparse
import json

SIZE = 10_000
REGIONS = 1_000_000
COUNT = SIZE * REGIONS
EARLY = 100_000
SPECIAL = 9_999
A, B = 0, 1


def _check(node, tree):
    if type(node) is not int or not 0 <= node < COUNT:
        raise ValueError("expected an integer slot in [0, 10000000000)")
    if type(tree) is not int or tree not in (A, B):
        raise ValueError("expected tree 0 or 1")


def _rotate(prefix, shift):
    """Rotate the last digit. The first digit uses 1..9, all others 0..9."""
    if prefix < 10:
        return (prefix - 1 + shift) % 9 + 1
    return prefix - prefix % 10 + (prefix + shift) % 10


def _early_region(group, j):
    """Inverse of _early_group. j is a digit in 0..9."""
    if group == SPECIAL:
        return 0 if j == 0 else j * SIZE + 5
    p, rank = divmod(group, 1111)
    if j == 0:
        # Concatenate suffixes of lengths 0, 1, 2, 3 for first digit p+4.
        scale = 1 if rank == 0 else 10 if rank < 11 else 100 if rank < 111 else 1000
        return ((p + 4) % 9 + 1) * scale + rank - (scale - 1) // 9
    suffix = 9 * rank + j - 1
    return (p + 1) * SIZE + suffix + (suffix >= 5)


def _early_group(r):
    if r == 0:
        return SPECIAL, 0
    if r < SIZE:
        scale = 1 if r < 10 else 10 if r < 100 else 100 if r < 1000 else 1000
        p = (r // scale - 1 - 4) % 9
        return p * 1111 + (scale - 1) // 9 + r % scale, 0
    lead, suffix = divmod(r, SIZE)
    if suffix == 5:
        return SPECIAL, lead
    rank, digit = divmod(suffix - (suffix > 5), 9)
    return (lead - 1) * 1111 + rank, digit + 1


def _late_prefix(group, branch):
    # Each early ten-region group has nine distinct late groups.
    if group == SPECIAL:
        return branch * SIZE
    p, rank = divmod(group, 1111)
    return ((p + 2) % 9 + 1) * SIZE + 9 * rank + branch


def _early_link(prefix):
    lead, suffix = divmod(prefix, SIZE)
    if suffix == 0:
        return SPECIAL, lead
    rank, digit = divmod(suffix - 1, 9)
    return (lead - 1 - 2) % 9 * 1111 + rank, digit + 1


def _swap(r, pos):
    """Involution from position to physical slot (or back) on the dual B tree."""
    if 0 < pos < 1000:
        if pos < 10:
            return pos * 1000
        if pos < 100:
            return pos // 10 * 1000 + 1 + pos % 10
        return pos // 100 * 1000 + 11 + pos % 100
    branch, tail = divmod(pos, 1000)
    if pos:
        if tail == 0:
            return branch
        if tail <= 10:
            return branch * 10 + tail - 1
        if tail <= 110:
            return branch * 100 + tail - 11
        if tail != 111:
            return pos
    if r == 0:
        return pos
    special = r < EARLY and r % SIZE == 5 and r >= SIZE
    # For p0005 the reserved leaf must use the late group with first digit p+2.
    target = (r // SIZE - 1 + 2) % 9 + 1 if special else 1
    reserved = target * 1000 + 111
    return reserved if pos == 0 else (0 if pos == reserved else pos)


def _shift(group, pos, tree, dual):
    """Parent region offset from the child, inside one ten-region group."""
    branch = pos if pos < 10 else pos // (10 if pos < 100 else 100 if pos < 1000 else 1000)
    away_a = branch > 4 + group % 2
    # Reverse 455 leaves on branch 5, the majority side in both group types.
    if not dual and 5000 <= pos < 5455:
        away_a = not away_a
    return tree - int(away_a)


def _move(r, pos, tree, dual, inverse=False):
    if r < EARLY:
        group, j = _early_group(r)
        delta = _shift(group, pos, tree, dual)
        return _early_region(group, (j - delta if inverse else j + delta) % 10)
    group, j = divmod(r, 10)
    delta = _shift(group, pos, tree, dual)
    return 10 * group + (j - delta if inverse else j + delta) % 10


class Layout:
    """One static assignment of physical slots to two abstract full trees."""

    def __init__(self, mode):
        if mode not in ("dual", "alternate"):
            raise ValueError("mode must be dual or alternate")
        self.mode = mode
        self.dual = mode == "dual"

    def _slot(self, r, pos, tree):
        return _swap(r, pos) if self.dual and tree == B else pos

    def _node(self, r, pos, tree):
        return r * SIZE + self._slot(r, pos, tree)

    def depth(self, node, tree):
        _check(node, tree)
        r, s = divmod(node, SIZE)
        pos = self._slot(r, s, tree)
        return 6 + len(str(pos)) if pos else (len(str(r)) if r else 0)

    def parent(self, node, tree):
        _check(node, tree)
        if node == 0:
            return None
        r, s = divmod(node, SIZE)
        pos = self._slot(r, s, tree)
        if pos == 0:
            prefix = r // 10
            up = _rotate(prefix, tree) if prefix else 0
        elif pos < 10 and r < EARLY:
            group, j = _early_group(r)
            up = _late_prefix(group, pos) * 10 + (j + tree) % 10
        else:
            up = _move(r, pos, tree, self.dual)
        return self._node(up, pos // 10, tree)

    def children(self, node, tree):
        _check(node, tree)
        r, s = divmod(node, SIZE)
        pos = self._slot(r, s, tree)
        if pos >= 1000:
            return ()
        if pos == 0:
            if r == 0:
                return tuple(self._node(j, 0, tree) for j in range(1, 10))
            if r < EARLY:
                base = 10 * _rotate(r, -tree)
                return tuple(self._node(base + j, 0, tree) for j in range(10))
            group, branch = _early_link(r // 10)
            target = _early_region(group, (r % 10 - tree) % 10)
            out = [self._node(target, branch, tree)]
            positions = range(1, 10)
        else:
            out = []
            positions = range(pos * 10, pos * 10 + 10)
        for child in positions:
            down = _move(r, child, tree, self.dual, inverse=True)
            out.append(self._node(down, child, tree))
        return tuple(out)

    def path(self, node, tree):
        chain = [node]
        for _ in range(11):
            node = self.parent(node, tree)
            if node is None:
                return tuple(reversed(chain))
            chain.append(node)
        raise ValueError("path exceeds ten hops")

    def inspect(self, node, stop_region=None):
        if stop_region is not None and (type(stop_region) is not int or
                                        not 0 <= stop_region < REGIONS):
            raise ValueError("invalid relay withdrawal region")
        paths = [self.path(node, tree) for tree in (A, B)]
        domains = [{v // SIZE for v in path[1:-1]} for path in paths]
        return dict(mode=self.mode, node=node, region=node // SIZE,
                    stop_region=stop_region, common_middle_regions=sorted(set.intersection(*domains)),
                    paths=[dict(tree="AB"[t], path=paths[t], children=self.children(node, t),
                                depth=len(paths[t])-1, survives=stop_region not in domains[t])
                           for t in (A, B)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", type=int)
    parser.add_argument("--mode", choices=("dual", "alternate"), required=True)
    parser.add_argument("--stop-region", type=int, help="stop forwarding, not reception or origin")
    args = parser.parse_args()
    print(json.dumps(Layout(args.mode).inspect(args.node, args.stop_region), indent=2))
