"""Calibrate one illustrative template. The template is not an online policy."""
from collections import Counter
from pathlib import Path
import csv
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from stage_reserve import Demand, Offer, choose, require

HERE = Path(__file__).resolve().parent
RULES = ("normal","barrier","staggered","overlap")
CASES = ("independent","shared","correlated","narrow_down","no_grant","all_weak")
REGION_PAIRS = 500_000
POOLS = 5
PER_POOL = 250


K = 1024
PROFILES = ("old-kib","governor-kib","all-kib","old-byte","governor-byte","all-byte")


def observations(profile):
    """B/s per direction, rounded up from worst observed four-second total."""
    require(profile in PROFILES,"profile")
    trials = ("loopback","repeat")
    if not profile.startswith("old"):
        trials += ("governor",)
    if profile.startswith("all"):
        trials += ("standard",)
    unit = K if profile.endswith("kib") else 1
    values = {"pose":[],"T":[],"D":[]}
    for trial in trials:
        rows = (HERE/f"shaped-{trial}-windows.jsonl").read_text(encoding="utf-8-sig")
        seen=set()
        for row in map(json.loads,rows.splitlines()):
            if row["load"] not in ("stage","pose") or row["cut"]:
                continue
            require(row["scope"]=="win-loopback" and row["kib"]==28,"calibration scope")
            key = "pose" if row["load"]=="pose" else row["mode"]
            require(row["accepted"]==row["attempted"]=={"pose":140,"T":200,"D":320}[key],
                    "incomplete segment")
            actual = row["pose_ack"] if key=="pose" else row["stage_ack"]
            observed = row["pose_seen"] if key=="pose" else row["copies"]
            require(actual==observed==row["accepted"],"lost calibration data")
            marker=(key,row["segment"],row["endpoint"])
            require(marker not in seen,"duplicate calibration data")
            seen.add(marker)
            values[key].append(row["active_bytes"]+row["drain_bytes"])
        require(len(seen)==12,"missing baseline")
    return {k:((max(v)+4*unit-1)//(4*unit))*unit for k,v in values.items()}


def fixture(case,service,charges):
    require(case in CASES and service in ("T","D"),"scenario")
    pose,stage = charges["pose"],charges[service]
    limits = {}
    offers = []
    # Upstream, downstream and grant limits are independent constraints.
    # Keep all existing pose streams, including those whose owner opts out.
    for side in ("left","right"):
        for way in ("up","down"):
            trunk = (42750 if case=="shared" else 48750)*K - POOLS*PER_POOL*pose
            limits[f"{side}.{way}"] = trunk
    for i in range(POOLS):
        cost = {}
        for side in ("left","right"):
            high = 0 if case=="all_weak" else 200
            eligible = sum(n for n,cap in ((high,56),(PER_POOL-high,28))
                           if cap*K>=pose+stage)
            require(all(cap*K>=pose for cap in (28,56)),"own stream does not fit")
            if case=="no_grant" and i==0 and side=="right":
                eligible=0
            seat = f"{side}.{i}.consent"
            limits[seat] = eligible
            cost[seat] = 1
            for way in ("up","down"):
                link = f"{side}.{i}.{way}"
                base = 7750 if case=="narrow_down" and side=="right" and way=="down" else 9750
                limits[link] = base*K-PER_POOL*pose
                cost[link] = cost[f"{side}.{way}"] = stage
        # One trigger can withdraw several pools at once.
        risk = str(int(i>=2)) if case=="correlated" else str(i)
        offers.append(Offer(str(i),frozenset((risk,)),cost))
    names = tuple(o.name for o in offers)
    return limits,offers,[Demand(service,PER_POOL*POOLS,names,names)]


def cut(case,service,rule,charge):
    """Separate capacity argument, no optimizer output."""
    q = charge[service]
    own = PER_POOL*charge["pose"]
    per = min(200,((7750 if case=="narrow_down" else 9750)*K-own)//q)
    if case=="all_weak":
        return 0
    active = POOLS-int(case=="no_grant")
    domains = 2 if case=="correlated" else active
    cap = active*per
    if rule!="normal":
        cap -= per*(3 if case=="correlated" else 1)
    trunk = ((42750 if case=="shared" else 48750)*K - POOLS*own)//q
    if rule=="overlap":
        # At least one domain has ceil(total/domains) old senders.
        trunk = trunk*domains//(domains+1)
    return min(PER_POOL*POOLS,cap,trunk)


def template(plan,offers):
    """Map fungible bookings to local primary and standby endpoint numbers.

    A common index denotes a matched pair of endpoints in the two regions.
    Backups for mutually exclusive triggers reuse the same spare indices.
    The example only uses one trigger per primary.
    """
    risk={}
    for o in offers:
        require(len(o.triggers)==1,"template needs single trigger classes")
        risk[o.name]=next(iter(o.triggers))
    occupied = Counter()
    for booking,n in plan.items():
        occupied[booking.primary]+=n
    next_primary,next_standby=Counter(),Counter()
    task = 0
    for booking,n in sorted(plan.items()):
        p,b = booking.primary,booking.backup
        i = next_primary[p]
        j = occupied[b]+next_standby[risk[p],b] if b else None
        yield (task,n,p,i,risk[p],b,j)
        next_primary[p]+=n
        if b:
            next_standby[risk[p],b]+=n
        task+=n


def solve(case,service,rule,charges):
    limits,offers,demand = fixture(case,service,charges)
    plan = choose(limits,offers,demand,rule)
    require(plan is not None,"no mandatory minimum")
    n = sum(plan.values())
    upper = cut(case,service,rule,charges)
    require(n==upper,("bound not attained",case,service,rule,n,upper))
    return n,list(template(plan,offers))


def report(profile):
    charges=observations(profile)
    for case in CASES:
        for service in ("T","D"):
            for rule in RULES:
                n,blocks=solve(case,service,rule,charges)
                yield (profile,case,service,rule,charges["pose"],charges[service],
                       PER_POOL*POOLS,n,PER_POOL*POOLS-n,n*REGION_PAIRS),blocks


if __name__=="__main__":
    out=csv.writer(sys.stdout,lineterminator="\n")
    if sys.argv[1:]==["--blocks"]:
        out.writerow(("profile","case","service","rule","first","count","pool","offset","risk","backup","spare"))
        for row,blocks in report("all-kib"):
            for block in blocks:
                out.writerow((*row[:4],*block))
    elif not sys.argv[1:]:
        out.writerow(("profile","case","service","rule","pose_Bps","stage_Bps","requested","admit","unserved","replicated_roles"))
        for profile in PROFILES:
            for row,_ in report(profile):
                out.writerow(row)
    else:
        raise SystemExit("use --blocks or no arguments")
