"""Extract two example groups from common_35, with both clock origins."""
from pathlib import Path
import sys
import csv
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from common_35 import construct, build, key, report


def emit(out):
    plan, phase = build(1)
    plans = construct(plan, phase)
    list(report(plans, phase))
    out.writerow("hz,group,cycle,sample_ns,start_ns".split(","))
    for hz,g,rows in ((35,754,plans[2]),(45,754,plans[1]),(80,0,plans[0])):
        picked = [r for r in rows if r[1]=="pose" and r[2]==g]
        assert len(picked)==hz and len({key(r) for r in picked})==hz
        for r in sorted(picked,key=key):
            assert r[0]%9==0 and 0<=r[5]<9*10**9
            out.writerow([hz,g,key(r),r[5]//9,r[0]//9])


if __name__=="__main__":
    emit(csv.writer(sys.stdout,lineterminator="\n"))
