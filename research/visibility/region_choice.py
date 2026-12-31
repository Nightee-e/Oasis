"""Largest set of non-regressing left regions that may use fair without port conflicts."""
from collections import deque
from functools import reduce
from math import gcd
from pathlib import Path
from runpy import run_path
import csv
import sys

a = run_path(str(Path(__file__).with_name("optional_access.py")))
m,q,K,HALF,check = (a[k] for k in ("m","q","K","HALF","check"))


def candidates(root,gate,mixed):
    universe,good = a["masks"](root,gate)
    selected = a["sender"](good) if mixed else good
    data = (root/(gate+"-rotated.bin")).read_bytes()
    starts = m["m"]["clock"]((root/"slots.bin").read_bytes(),
                           list(map(int,(root/"carry.txt").read_text().split())))
    at = {}
    for h,x in enumerate(starts[:m["N"]]):
        g = m["s"]["at"](data,h)
        if g<m["K"] and (g,(x//m["B"]-m["PHASE"][g])//100%90) in selected:
            at[h] = g
    check(len(at)==len(selected) and set(at.values())==a["groups"](selected),"selected slots")
    return at


def gains(added,removed,k,half,mixed):
    if not mixed:
        return [len(added)-len(removed)]*half
    def delta(i):
        return (sum(a["accepts"](i,g,half) for g in added)-
                sum(a["accepts"](i,g,half) for g in removed))
    usual = [delta(i) for i in range(3)]
    return [usual[i%3] if i<=half-k else delta(i) for i in range(half)]


def closure(changes,edges,eligible):
    half = len(changes)
    distance = [0 if n<0 else -1 for n in changes]
    banned = bytearray(n<0 for n in changes)
    queue = deque(i for i,x in enumerate(banned) if x)
    while queue:
        u = queue.popleft()
        for g,h in edges:
            s = (u+g-h)%half
            if not banned[s] and eligible[(u+g)%half]:
                distance[s] = distance[u]+1
                banned[s] = 1
                queue.append(s)
    return bytearray(1-v for v in banned),max(distance,default=-1)


def count_links(choice,edges,eligible):
    half = len(choice)
    return sum(1 for g,h in edges for target in range(half)
               if eligible[target] and choice[(target-h)%half] and not choice[(target-g)%half])


def receiver_delta(choice,added,removed,eligible):
    half = len(choice)
    if all(choice) or not any(choice):
        d = (len(added)-len(removed))*choice[0]
        return [d*v for v in eligible]
    return [sum(choice[(i-g)%half] for g in added)-sum(choice[(i-g)%half] for g in removed)
            if enabled else 0 for i,enabled in enumerate(eligible)]


FIELDS = ("gate permission common_changes gcd negative zero positive naive_conflicts "
          "new_regions improved gain depth").split()


def test(old,new,k,half,mixed):
    edges = [(old[i],new[i]) for i in sorted(old.keys()&new.keys()) if old[i]!=new[i]]
    added = set(new.values())-set(old.values())
    removed = set(old.values())-set(new.values())
    eligible = bytearray(not mixed or (half+j)%3!=0 for j in range(half))
    delta = gains(added,removed,k,half,mixed)
    choice,depth = closure(delta,set(edges),eligible)
    all_ok = bytearray(x>=0 for x in delta)
    check(all(x>=0 or not chosen for x,chosen in zip(delta,choice)),"negative left")
    conflict = 0
    if not all(all_ok):
        conflict = count_links(all_ok,edges,eligible)
    if any(choice) and not all(choice):
        check(not count_links(choice,edges,eligible),"conflict after closure")
    right = receiver_delta(choice,added,removed,eligible)
    gain = sum(x for x,v in zip(delta,choice) if v)
    check(gain==sum(right),"aggregate")
    return (len(edges),reduce(gcd,(abs(u-v) for u,v in edges),half),
            sum(v<0 for v in delta),delta.count(0),sum(v>0 for v in delta),conflict,
            sum(choice),sum(v and x>0 for v,x in zip(choice,delta)),gain,
            depth)


def report(src,dst):
    for gate in ("early","original"):
        for mixed in (False,True):
            old,new = [candidates(root,gate,mixed) for root in (src,dst)]
            yield gate,("mixed" if mixed else "full"),*test(old,new,K,HALF,mixed)


if __name__=="__main__":
    w = csv.writer(sys.stdout,lineterminator="\n")
    w.writerow(FIELDS)
    w.writerows(report(*map(Path,sys.argv[1:])))
