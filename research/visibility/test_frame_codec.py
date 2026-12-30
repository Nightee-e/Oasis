"""Independent exact reference for the public 100-byte -> compact -> 100-byte vectors."""
import csv
import math
import struct
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def rows(name):
    with (HERE/name).open(encoding="ascii", newline="") as f:
        return list(csv.DictReader(f))


def ref(row):
    raw = bytes.fromhex(row["raw"])
    tag, slot, epoch, *xyz = struct.unpack("<BHIiii", bytes.fromhex(row["anchor"]))
    assert tag == 0x2a and slot < 10000
    assert bytes.fromhex(row["receipt"]) == struct.pack("<BHI", 0x2b, slot, epoch)
    t = "ABC".index(row["tier"])
    s = 256 << t
    b = 9+2*t
    src = list(struct.iter_unpack("<7f", raw[16:]))
    decoded = bytearray(raw[:16])
    grid = [[math.floor(x*s) for x in v[:3]] for v in src]
    fields = [(x-s*a+32*s,14+t) for x,a in zip(grid[0],xyz)]
    hands = 0
    for v in grid[1:]:
        for x,h in zip(v,grid[0]):
            hands = hands*(4*s+1) + (x-h+2*s)
    n = 6*(10+t)
    fields.append((hands % (1<<n), n))
    header = struct.pack("<BHI", 0x21+t+(hands>>n)*128, slot, epoch)
    for v,point in zip(src, grid):
        coords = []
        for x in point:
            mid = (x+0.5)/s
            rounded, = struct.unpack("<f", struct.pack("<f", mid))
            coords.append(mid if mid==rounded else x/s)
        q = v[3:]
        i = max(range(4),key=lambda j:abs(q[j]))
        fields.append((i,2))
        z = math.copysign(math.sqrt(sum(x*x for x in q)),q[i])
        r = math.sqrt(0.5)
        unit = [0.]*4
        for j,x in enumerate(q):
            if i==j:
                continue
            code = math.floor(0.5 + (x/z+r)*(2**b-1)/(2*r))
            fields.append((code,b))
            unit[j] = (2*code/(2**b-1)-1)*r
        unit[i] = math.sqrt(1-sum(x*x for x in unit))
        decoded.extend(struct.pack("<7f", *coords,*unit))
    payload = 0
    for code,width in reversed(fields):
        assert 0<=code<1<<width
        payload = (payload<<width)+code
    return header+raw[:16]+payload.to_bytes([24,27,31][t],"little"), decoded


class FrameTest(unittest.TestCase):
    def test_vectors(self):
        data = rows("frame-vectors.csv")
        self.assertEqual([(int(x["case"]),x["tier"]) for x in data],
                         [(i,t) for i in range(5) for t in "ABC"])
        for row in data:
            packed, decoded = ref(row)
            self.assertEqual(packed.hex(),row["packed"])
            self.assertEqual(decoded.hex(),row["decoded"])
            self.assertEqual(bool(packed[0]&128),int(row["case"])==2)

    def test_sizes_and_packing(self):
        for i in range(3):
            low = 1<<(6*(10+i))
            count = (4*(256<<i)+1)**6
            self.assertLess(low,count)
            self.assertLess(count,2*low)
            bits = 3*(14+i)+6*(10+i)+3*(2+3*(9+2*i))
            self.assertEqual(23+(bits+7)//8,[47,50,54][i])
        # f32 packing witness at 1 mm tolerance, independent of a wire implementation.
        step = 2100
        head = len(range(-32*(1<<20),32*(1<<20),step))
        hand = 2*((2<<20)//step)+1
        self.assertGreater(step/2**20,0.002)
        # Multiples of 4/2^20 throughout [-34,34] are exactly representable.
        self.assertEqual(step%4,0)
        self.assertGreater(head**3*hand**6,2**110)
        self.assertGreater(10000*(110+128),2*132760*8)

    def test_error_summary(self):
        data = rows("frame-errors.csv")
        self.assertEqual([(x["group"],x["tier"],x["part"]) for x in data],
            [(g,t,p) for g in ["near","far"] for t in "ABC" for p in ("head","left","right")])
        for x in data:
            t = "ABC".index(x["tier"])
            axis = 500/(256<<t)
            self.assertEqual(int(x["n"]),100000)
            self.assertEqual(int(x["bytes"]),[47,50,54][t])
            self.assertEqual(float(x["axis_max_mm"]),axis)
            self.assertGreater(float(x["decimal_max_mm"]),2/(1<<t))
            for key,limit in [("mm",math.sqrt(3)*axis+5.1e-8),("deg",float(x["bound_deg"]))]:
                q = [float(x[j+"_"+key]) for j in ("p50","p95","max")]
                self.assertTrue(0<=q[0]<=q[1]<=q[2]<=limit)
            m = 2**(9+2*t)-1
            h = math.sqrt(0.5)/m
            drift = 3*h+3*h*h
            chord = math.sqrt(3*h*h+(0.5-math.sqrt(0.25-drift))**2)+2e-7
            self.assertAlmostEqual(float(x["bound_deg"]),math.degrees(4*math.asin(chord/2)),places=6)


if __name__=="__main__":
    unittest.main()
