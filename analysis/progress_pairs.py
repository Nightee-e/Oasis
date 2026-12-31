"""Audit matched release runs for timing, expired jobs and ingress scheduling."""
from collections import Counter
from pathlib import Path
import argparse

import nested_pairs as n
import switch_calendar as calendar

check = n.check
BINS = "unselected absent late_input gate skipped failed late_call lost late_decode timely".split()
GAPS = "pack_gap_ns ready_gap_ns release_gap_ns call_gap_ns decode_gap_ns".split()
EXTRA = ("source_failed source_missing w_group w_first".split()+["w_"+b for b in BINS]+
         "packed_late after_pack w_packed_late w_after_pack".split()+GAPS+
         "miss_group miss_first miss_len miss_span_ns gap_group gap_before gap_after gap_ns".split()+
         ["miss_"+b for b in BINS]+["miss_packed_late","miss_after_pack"])
PRUNE = ("cut_required cut_optional before_late queued_late in_pack_late after_pack_loss "
         "resume_gap_ns pack_max_ns send_max_ns").split()
STAGES = n.FIELDS[5:13]
CROSS = [f"x_{i}_{j}" for i in range(8) for j in range(8)]


def read(path):
    with path.open(encoding="ascii") as stream:
        header = stream.readline()
    variant = PRUNE if ",cut_required," in header else []
    if ",rerouted," in header:
        variant = variant+["rerouted"]
    cross = CROSS if "rerouted" in variant and "cut_required" in variant else []
    return n.base["read"](path,n.FIELDS+n.GUARD+EXTRA+variant+["partial"]+cross)


def verify_transitions(base,row):
    for i,field in enumerate(STAGES):
        check(sum(row[f"x_{i}_{j}"] for j in range(8))==base[field],"original count")
        check(sum(row[f"x_{j}_{i}"] for j in range(8))==row[field],"current count")
        if base is row:
            check(row[f"x_{i}_{i}"]==base[field],"self comparison")
    check(row["main8"]-row["x_7_7"]==row["gain8"] and
          base["main8"]-row["x_7_7"]==row["drop8"],"changed IDs")


def interval(generations,ns):
    # 100 ticks between nominal samples, 9 ticks/ms, at most 8 ms from
    # first-hop start to timely decode. Avoid rounded generation periods.
    check(generations>0 and abs(9*ns-generations*100_000_000)<=72_000_000,"decode interval")


def audit(rows):
    pairs = n.audit(rows)
    for r in rows:
        if CROSS[0] in r:
            verify_transitions(pairs[r["trial"],r["prep"]][0],r)
        check(r["partial"] in (0,1) and r["partial"]==rows[0]["partial"],"permission")
        prune = "cut_required" in r
        if "rerouted" in r:
            check(r["rerouted"]==r["mode"]*(232848,231568)[r["prep"]],"ingress assignment")
        cut,opt = r.get("cut_required",0),r.get("cut_optional",0)
        missing = r["source_missing"]+r["source_failed"]
        check(0<=r["absent"]-cut<=missing<=450000-r["required"]-opt+r["absent"]-cut,"first hop")
        if prune:
            enabled = "rerouted" in r or r["mode"]
            check(cut==r["before_late"]*enabled and opt<=r["optional"]*enabled and
                  opt+r["admitted_extra"]<=r["optional"],"skips")
            check(r["queued_late"]<=r["before_late"] and r["pack_max_ns"]>0 and
                  r["send_max_ns"]>0,"worker timing")
            check(r["before_late"]+r["in_pack_late"]+r["after_pack_loss"]==
                  r["late_input"]+r["absent"],"ingress losses")
            check(r["after_pack"]<=r["after_pack_loss"] and
                  r["packed_late"]<=r["before_late"]-cut+r["in_pack_late"],"late attribution")
        check(r["w_group"]<1250 and r["w_first"]<=270 and r["w_timely"]==r["floor8"],"worst")
        limits = [10+r["prep"],r["absent"],r["late_input"],r["missed_gate"],r["skipped"],
                  r["failed"],0,r["lost"],r["late"],r["main8"]]
        check(all(r["w_"+k]<=v for k,v in zip(BINS,limits)),"window stages")
        start,size = r["miss_first"],r["miss_len"]
        check(r["miss_group"]<1250 and start+size<=360 and size==r["total_run"],"streak")
        check(r["miss_timely"]==r["miss_late_call"]==0,"streak contains success")
        for prefix,length in (("w_",90),("miss_",size)):
            check(sum(r[prefix+k] for k in BINS)==length,"bins")
        traced = prune or "rerouted" in r or r["mode"]
        for prefix in ("","w_","miss_"):
            check(r[prefix+"packed_late"]+r[prefix+"after_pack"]==
                  traced*r[prefix+"late_input"],"pack split")
        check(all(r["w_"+k]<=r[k] for k in ("packed_late","after_pack")),"window split")
        check((r["pack_gap_ns"]>0)==bool(traced),"probe state")
        span = r["miss_span_ns"]
        if start>0 and start+size<360:
            interval(size+1,span)
        else:
            check(span==0,"censored")
        left,right = r["gap_before"],r["gap_after"]
        check(r["gap_group"]<1250 and left<right<360 and right-left<=size+1,"gap indices")
        interval(right-left,r["gap_ns"])
        check(r["gap_ns"]>=span,"maximum")
    return pairs


def verify_layout(rows,root):
    phase = (root/"phases.bin").read_bytes()
    slots = (root/"slots.bin").read_bytes()
    for p,name in enumerate(("original-rotated","early-rotated")):
        lag = (root/(name+"-bounds.bin")).read_bytes()
        _,positions = calendar.load(root,name,phase,slots,lag)
        for r in rows:
            if r["prep"]!=p:
                continue
            def selected(g,c,mandatory=False):
                t = (c%90)*100+phase[g]
                if (t,g) not in positions:
                    return False
                if positions[t,g][0]-t<54:
                    return True
                return not mandatory and (not r["partial"] or
                    ((c+g)%2==0 and (500000+(499999+g)%500000)%3!=0))
            for key,size in (("w",90),("miss",r["miss_len"])):
                g,start = r[key+"_group"],r[key+"_first"]
                check(sum(not selected(g,c,key=="w") for c in range(start,start+size))==
                      r[key+"_unselected"],"unselected IDs")
            for c in (r["miss_first"]-1,r["miss_first"]+r["miss_len"]):
                check(not 0<=c<360 or selected(r["miss_group"],c),"streak neighbor")
            for c in (r["gap_before"],r["gap_after"]):
                check(selected(r["gap_group"],c),"interval endpoint")


def report(path,root):
    rows = read(path)
    pairs = audit(rows)
    if root:
        verify_layout(rows,root)
    print(path,"partial",rows[0]["partial"])
    fields = ("main8 groups8 total_groups extra8 absent late_input packed_late after_pack "
              "missed_gate skipped late source_failed source_missing").split()
    peaks = GAPS
    if "cut_required" in rows[0]:
        fields += PRUNE[:6]
        peaks = GAPS+PRUNE[6:]
    print("mode",*fields,"min_floor max_run max_gap_ns",*peaks)
    for m in (0,1):
        group = [pair[m] for pair in pairs.values()]
        total = sum((Counter(r) for r in group),Counter())
        print(m,*(total[k] for k in fields),min(r["floor8"] for r in group),
              *(max(r[k] for r in group) for k in ["miss_len","gap_ns"]+peaks))
        print("entry losses",total["late_input"]+total["absent"])
        print("worst sums",*[total["w_"+k] for k in BINS+["packed_late","after_pack"]])
        if m and CROSS[0] in group[0]:
            print("stage",*STAGES[:-1])
            print("gain8",*(total[f"x_{i}_7"] for i in range(7)))
            print("drop8",*(total[f"x_7_{i}"] for i in range(7)))
    for field in ("groups8","main8","late_input","total_run","gap_ns"):
        print(field,"on-off",*[pair[1][field]-pair[0][field] for pair in pairs.values()])


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--kept",type=Path,help="cross-check nominal IDs in the kept layouts")
    parser.add_argument("files",nargs="+",type=Path)
    args = parser.parse_args()
    for path in args.files:
        report(path,args.kept)
