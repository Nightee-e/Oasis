"""Offline checks on the two hosts' archived observations, not a networking test."""
import json
from pathlib import Path
import unittest


def rows(name):
    return [json.loads(line) for line in Path(__file__).with_name(name+".jsonl").read_text().splitlines()]


class Receipts(unittest.TestCase):
    def paired(self,name,count,total):
        win,mac = (rows(name+"-"+side) for side in ("windows","mac"))
        self.assertEqual((len(win),len(mac)),(count,count))
        for i,(a,b) in enumerate(zip(win,mac)):
            self.assertEqual((a["role"],b["role"]),("win","mac"))
            self.assertEqual(a["segment"],i)
            for key in ("segment","hz","policy","protocol","run","width","attempted"):
                self.assertEqual(a.get(key),b.get(key))
            for local,peer in ((a,b),(b,a)):
                self.assertEqual(local["attempted"],peer["received"])
                self.assertEqual(local["ack"],peer["received"])
                self.assertLessEqual(local["plan_ack8"],local["ack8"])
        self.assertEqual(sum(r["attempted"] for r in win),total)

    def test_timing_and_codecs(self):
        self.paired("lan31",22,5371)
        for run in ("udp","quic","quic3","udp4"):
            self.paired("clock-link-"+run,6,1756)

    def test_world_retry(self):
        win,mac = rows("lan-world-windows"),rows("lan-world-mac")
        self.assertEqual((len(win),len(mac)),(7,6))
        self.assertEqual(win[2],win[3])
        self.assertGreaterEqual(mac[2]["tries"],2)
        self.assertEqual(win[:3]+win[4:],[{k:v for k,v in r.items() if k not in
                         ("elapsed_ns","tries")} for r in mac])
        self.assertIsNone(mac[3]["b"])
        self.assertEqual((mac[-1]["a"],mac[-1]["b"],mac[-1]["epoch"]),(9,9,2))

    def test_logical_path_outages(self):
        win = rows("lan-stage-1-windows")+rows("lan-stage-2-windows")
        mac = rows("lan-stage-mac")
        self.assertEqual((len(win),len(mac)),(16,16))
        for a,b in zip(win,mac):
            for key in ("turn","segment","mode","fault","floor"):
                self.assertEqual(a[key],b[key])
            for r,peer in ((a,b),(b,a)):
                cuts = r["fault"].bit_count()
                self.assertEqual(r["unique"],160 if cuts==2 else 185 if cuts and r["mode"]=="T" else 200)
                self.assertEqual(r["sent"],peer["received"])
                self.assertEqual(r["ack"],peer["received"])
                self.assertEqual(r["pose_sent"],[45]+[r["floor"]]*3+[45])
                self.assertEqual(sum(r["pose_sent"]),peer["pose_received"])
                self.assertEqual(r["pose_ack"],peer["pose_received"])
                self.assertEqual(r["unauthorized"],0)

    def test_isolated_counts(self):
        for run in ("loopback","repeat","governor"):
            with self.subTest(run=run):
                self.check_isolated(rows("shaped-"+run+"-windows"))

    def check_isolated(self,data):
        self.assertEqual(len(data),24)
        for kind in ("mixed","pose","stage"):
            block = [r for r in data if r["load"]==kind]
            self.assertEqual(len(block),8)
            self.assertEqual(sum(r["pose_seen"] for r in block),0 if kind=="stage" else 1120)
            self.assertEqual(sum(r["unique"] for r in block),0 if kind=="pose" else 1250)
            for r in block:
                self.assertEqual(r["scope"],"win-loopback")
                self.assertEqual(r["attempted"],r["pose_ack"]+r["stage_ack"])

    def test_bounded_queue(self):
        original = [r for r in rows("shaped-governor-windows") if r["load"]=="mixed"]
        capped = rows("shaped-queue-windows")
        self.check_queue(original,capped)

    def test_standard_lock(self):
        data = rows("shaped-standard-windows")
        self.check_isolated([r for r in data if r["load"]!="queue"])
        self.check_queue([r for r in data if r["load"]=="mixed"],
                         [r for r in data if r["load"]=="queue"])

    def check_queue(self,original,capped):
        self.assertEqual(len(capped),8)
        for before,r in zip(original,capped,strict=True):
            for key in ("scope","kib","cut","mode","endpoint","segment","attempted"):
                self.assertEqual(before[key],r[key])
            peer = next(p for p in capped if p["segment"]==r["segment"]
                        and p["endpoint"]!=r["endpoint"])
            self.assertEqual(r["accepted"],r["attempted"])
            self.assertLessEqual(r["pose_ack8"],r["pose_ack"])
            self.assertLessEqual(r["pose_ack"],peer["pose_seen"])
            self.assertLessEqual(r["stage_ack"],peer["copies"])
            self.assertLessEqual(r["ack50"],peer["unique"])


if __name__=="__main__":
    unittest.main()
