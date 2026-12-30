"""Independent verification of sparse cuts and (when supplied) final calendars."""
import csv
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import floor_check as c
from shared_schedule import bounds

HERE = Path(__file__).resolve().parent
K,T,N=c.K,c.T,c.N


def rows(path):
    with path.open(encoding="ascii",newline="") as f:
        return list(csv.DictReader(f))


def verify_peak(ages,phase,slots,lag,row):
    # For this fixed admitted set, each success limits its own completion
    # relative to the preceding admitted generation. Work in unrolled time.
    target=int(row["rejected_peak"])
    start,length,n,capacity=list(map(int,list(row.values())[3:]))
    c.check(row["kind"]=="interval" and 0<=start<T and 0<length<=T,"kind")
    end=start+length
    c.check(sum((slots+slots)[start:end])==capacity,"service")
    forced=0
    for g in range(K):
        selected=[j for j in range(90) if ages[j*K+g]]
        for last,j in zip([selected[-1]-90]+selected,selected):
            stamp=100*j+phase[g]
            wait=lag[j*K+g]
            last_slot=min(62,target-10-100*(j-last))
            c.check(wait<=last_slot,"empty eligibility interval")
            release=(stamp+wait-start)%T+start
            due=release+last_slot-wait
            forced+=due<end
    c.check(forced==n and n>capacity,"peak witness")


def tables():
    with TemporaryDirectory() as tmp:
        labels=c.core["p"]["prepare"](Path(tmp))
        for label,folder,_ in labels:
            if label=="defer":
                continue
            data=[(folder/f"lag-1-{s}.bin").read_bytes() for s in range(4)]
            for regime,lag in bounds(data):
                yield f"{label}-{regime}",lag


def audit_folder(path):
    _,slots,phase,_=c.core["p"]["J"]["pattern"](90,3)
    slots,phase=bytes(slots),bytes(phase)
    c.check((path/"slots.bin").read_bytes()==slots,"slots")
    c.check((path/"phases.bin").read_bytes()==phase,"phases")
    results=rows(HERE/"floor-results.csv")
    c.check(results==rows(path/"shared-schedule.csv"),"published summaries")
    for (name,lag),r,w in zip(tables(),results,rows(HERE/"floor-age.csv")):
        c.check(name==w["name"]==r["input"]+"-"+r["bound"],"table")
        c.check((path/f"{name}-bounds.bin").read_bytes()==lag,"bounds")
        ages=c.verify((path/f"{name}.bin").read_bytes(),phase,slots,lag)
        seen=c.audit(ages)
        c.check(seen==[int(r[k]) for k in "assigned miss worst run empty stale peak gap".split()],"metrics")
        c.check(int(w["rejected_peak"])+1==seen[6],"target")
        verify_peak(ages,phase,slots,lag,w)
        print(name,seen)


class FloorTests(unittest.TestCase):
    def test_all_bounds(self):
        _,slots,phase,_=c.core["p"]["J"]["pattern"](90,3)
        files=[rows(HERE/name) for name in ("shared-schedule.csv","floor-results.csv",
                                            "floor-cuts.csv","floor-age.csv")]
        self.assertEqual(list(map(len,files)),[6]*4)
        cases=list(tables())
        self.assertEqual(len(cases),6)
        for (name,lag),base,result,cut,age in zip(cases,*files):
            self.assertEqual(name,cut["name"])
            self.assertEqual(name,age["name"])
            self.assertEqual(name,result["input"]+"-"+result["bound"])
            self.assertEqual(name,base["input"]+"-"+base["bound"])
            mask=c.decode(cut["group_ranges"],K)+c.decode(cut["tick_ranges"],T)
            cert=c.proof(phase,slots,lag,mask)
            self.assertEqual(cert,[int(cut[k]) for k in "groups ticks forced capacity ceiling".split()])
            self.assertEqual(int(result["worst"]),cert[-1])
            self.assertEqual(int(result["peak"]),int(age["rejected_peak"])+1)
            self.assertEqual(result["assigned"],base["assigned"])
            self.assertEqual(result["miss"],base["miss"])
            self.assertEqual(c.run_bound(name,phase,slots,lag,int(result["assigned"])),int(result["run"]))
            self.assertLessEqual(int(result["run"]),2)
            self.assertGreaterEqual(int(result["worst"]),int(base["worst"]))

    def test_overlapping_ranges(self):
        with self.assertRaises(ValueError):
            c.decode("0-2 1-3",4)
        with self.assertRaises(ValueError):
            c.decode("3-5",4)
        self.assertEqual(c.decode("2-4 7-8",9),bytes([0,0,1,1,0,0,0,1,0]))


if __name__=="__main__":
    if len(sys.argv)==2:
        audit_folder(Path(sys.argv.pop()))
    unittest.main()
