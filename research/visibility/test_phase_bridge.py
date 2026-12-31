"""End-to-end fixtures are generated from both Windows programs."""
from itertools import product
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import phase_bridge as bridge
import phase_switch as switch


class Grants(unittest.TestCase):
    def test_no_late_or_unrequested_bonus(self):
        for epoch, mode, candidate, approved in product((0,1), ("aligned","fair"),
                                                           ("aligned","fair"), (False,True)):
            permit = (epoch,candidate)
            self.assertEqual(switch.allowed(1,permit,mode,"bonus",approved),
                             approved and epoch==1 and candidate==mode)
            self.assertEqual(switch.allowed(1,permit,mode,"base",approved),approved)
            self.assertFalse(switch.allowed(1,None,mode,"bonus",approved))
            self.assertEqual(switch.allowed(1,None,mode,"base",approved),approved)


@unittest.skipUnless(shutil.which("rustc") and sys.version_info >= (3,10),
                     "generate Windows fixtures with rustc and Python 3.10+")
class Tables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = root = Path(temp.name)
        for name in ("dual_slots","dual_exchange"):
            subprocess.run(["rustc","--edition=2021","-O",ROOT/"analysis"/(name+".rs"),
                            "-o",root/name],check=True)
        with (root/"a.csv").open("wb") as f:
            subprocess.run([root/"dual_slots","--fixed-base"],stdout=f,check=True)
        with (root/"f.csv").open("wb") as f:
            subprocess.run([sys.executable,"-B",ROOT/"analysis/fixed_share.py",
                            root/"a.csv","--emit"],stdout=f,check=True)
        cls.inputs = bridge.read_pair(root/"a.csv",root/"f.csv")

    def test_three_plans(self):
        for mode, tail, failures, high_gap in (("original",448952,878,24637632),
                                               ("spread",1106936,0,25162112),
                                               ("protected",1040184,0,24637632)):
            plans,phase,bound,missing = bridge.common(self.inputs,mode)
            self.assertEqual((bound,missing),(tail,failures))
            for old,new in zip(self.inputs,plans):
                def identities(plan):
                    return sorted((g,at//100000000) for _,k,g,_,_,at,_ in plan if k=="pose")
                self.assertEqual(identities(old),identities(new))
            result = bridge.validate(plans,phase)
            self.assertEqual(result[0][-1],high_gap)
            self.assertEqual(result[6][-1],57885280)
            if mode=="protected":
                self.assertEqual(min(z[3] for z in result),1040184)
                dest = self.root/"saved"
                bridge.export(plans,phase,dest)
                self.assertEqual(switch.receive(dest),(plans,phase))
                self.assertEqual(switch.compare(plans),(42500,1524,12226,20))
                seams = list(switch.windows(plans))
                self.assertEqual(len(seams),9)
                self.assertEqual(sorted(z for _,_,z in seams),[34]*8+[45])

    def test_omissions_and_wrong_fallback(self):
        plans,phase,_,_ = bridge.common(self.inputs,"protected")
        a,f,b = plans
        fixed = set(b)
        for j,(mode,rows) in enumerate(zip(("aligned","fair"),(a,f))):
            active = set()
            for t,k,g,n,size,at,due in rows:
                if k != "pose":
                    continue
                layer = "base" if (t,k,g,n,size,at,due) in fixed else "bonus"
                grant = (None,(j-1,mode),(j,mode))[(t//9+g)%3]
                if switch.allowed(j,grant,mode,layer,True):
                    active.add((t,g,at))
            self.assertTrue({(t,g,at) for t,k,g,_,_,at,_ in fixed
                             if k=="pose"}.issubset(active))
            self.assertTrue(42500 < len(active) < 56250)
        # The first changed bonus collides if a sender keeps an expired grant.
        self.assertEqual([next(g for t,k,g,*_ in rows
                               if k=="pose" and t==7400000*9) for rows in (a,f)], [0,312])
        for position, partner, slot in ((64,5000080064,0),(4999960096,5000080096,312)):
            reply = subprocess.check_output([self.root/"dual_exchange",str(position)],
                                            text=True).splitlines()[0]
            self.assertIn("partner "+str(partner)+",",reply)
            self.assertTrue(reply.endswith("slot "+str(slot)))

    def test_reject_edited_base(self):
        a,f,b = self.inputs
        b = list(b)
        i = next(j for j,r in enumerate(b) if r[1]=="pose")
        b[i] = (b[i][0]+9,*b[i][1:])
        with self.assertRaisesRegex(ValueError, "missing original base"):
            bridge.validate([a,f,b],[0]*1250)


if __name__=="__main__":
    unittest.main()
