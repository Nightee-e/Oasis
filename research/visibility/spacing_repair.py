"""Verify a two-entry change. Build an isolated, versioned input for offline replay."""
from pathlib import Path
from runpy import run_path
from shutil import copyfile
import csv
import sys

HERE = Path(__file__).resolve().parent
q = run_path(str(HERE/"optional_spacing.py"))
m,B,S,P,K,check = (q[k] for k in ("m","B","SPACING","PERIOD","K","check"))
D = 192
FIELDS = ("gate fixed_extra_at_192 blocked_position after_extra min_changes attained_ns "
          "upper_ns chain_cut min_slack_ns required_reserve_ns").split()


def forced_end(data,plan,rows):
    """All free jobs within tick 554 have the same urgent deadline."""
    old,starts = data[0],data[6]
    tick = [i for i,x in enumerate(starts[:len(plan)]) if x//B==554]
    check(tick==list(range(6521,6543)),"critical tick")
    by_pos = {r.position:r for r in rows}
    end = by_pos[tick[-1]]
    check(old[tick[-1]]!=plan[tick[-1]],"last entry must move")
    for i in tick:
        r = by_pos[i]
        check(not r.optional and (old[i]==plan[i] or r.due==end.due),"movable deadline")
    # Retain every entry which still matches the 1000 us table, and all
    # previously selected IDs in their own ticks. A free job must end the tick.
    lo = by_pos[tick[0]].lo
    check(lo+21*S+22*(D+1)==end.due+6,"uniform upper bound")


def copy_inputs(result,src,dst,gate):
    data = m["inputs"](result,gate)
    name = gate+"-rotated"
    raw = (src/(name+".bin")).read_bytes()
    fee = (src/(name+"-prices.bin")).read_bytes()
    for f in ("slots.bin","phases.bin","carry.txt",name+"-bounds.bin"):
        check((src/f).read_bytes()==(result/"spread-1000"/f).read_bytes(),"clock or lag")
        if not (dst/f).exists():
            copyfile(src/f,dst/f)
    check(len(fee)==m["N"]+1,"dual width")
    copyfile(src/(name+"-prices.bin"),dst/(name+"-prices.bin"))
    plan = m["ids"](raw,data[6],data[4],data[5])
    before = [r for r,_ in q["load"](src,gate)]
    chosen,blocked = q["screen"](before,S,P,D)
    check([r.position for r in blocked]==([62098] if gate=="original" else []),"blocked")
    check(q["forward"](chosen,S,P,D) is not None,"joint feasibility")
    if blocked:
        i = blocked[0].position
        check(data[6][i]//B==data[6][i+1]//B==4986,"same tick")
        check([x%K for x in plan[i:i+2]]==[526,588],"swap IDs")
        plan[i],plan[i+1] = plan[i+1],plan[i]
    new = m["encode"](plan)
    check(m["ids"](new,data[6],data[4],data[5])==plan,"absolute generations")
    prior = m["audit"](data,raw,fee)
    check(m["audit"](data,new,fee)==prior,"preserve values and price proof")
    (dst/(name+".bin")).write_bytes(new)
    after = [r for r,_ in q["load"](dst,gate)]
    forced_end(data,plan,after)
    times = q["forward"](after,S,P,D)
    check(times is not None and q["forward"](after,S,P,D+1) is None,"tight delay")
    caps = q["limits"](after,S,P,D)
    option = [(r,t) for r,t in zip(after,times) if r.optional]
    check(all(t<=caps[r.position][-1] for r,t in option),"all fit with caps")
    # Keep caps separate from the layout. Entries are valid only for this
    # exact clock origin, gate, version and service period.
    with (dst/(gate+"-caps.csv")).open("x",newline="",encoding="ascii") as f:
        w = csv.writer(f,lineterminator="\n")
        w.writerow(["position","group","lo_ns","hi_ns","cap_ns"])
        for r,t in option:
            w.writerow([r.position,plan[r.position]%K,r.lo,r.hi,caps[r.position][-1]])
    margin = min(caps[r.position][-1]-r.lo for r,t in option)
    trim = sum(caps[r.position][-1]<r.hi for r,t in option)
    tail = min(r.due-t for r,t in zip(after,times) if not r.optional)
    info = [gate,len(option)-len(blocked),blocked[0].position if blocked else -1,
            len(option),2*len(blocked),D,D,trim,margin,tail]
    return info,[gate,*prior]


def build(result,src,dst):
    dst.mkdir()
    with (dst/"nested-service.csv").open("x",newline="",encoding="ascii") as f:
        table = csv.writer(f,lineterminator="\n")
        table.writerow(m["FIELDS"])
        out = csv.writer(sys.stdout,lineterminator="\n")
        out.writerow(FIELDS)
        for gate in ("early","original"):
            info,values = copy_inputs(result,src,dst,gate)
            table.writerow(values)
            out.writerow(info)


if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("spacing_repair.py RESULT NESTED NEW_DIRECTORY")
    build(*map(Path,sys.argv[1:]))
