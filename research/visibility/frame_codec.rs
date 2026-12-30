//! Research-only, independent 100-byte pose samples. No clock conversion, authority or transport.
use std::f64::consts::FRAC_1_SQRT_2 as R;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Frame {
    pub seq: u64,
    pub micros: u64,
    pub parts: [[f32; 7]; 3],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error { Length, Tag, Binding, World, Rotation, Rebase, Reach, Code, Padding }

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Anchor {
    pub slot: u16,
    pub epoch: u32,
    pub metres: [i32; 3],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Tier { A = 0x21, B = 0x22, C = 0x23 }

pub const TIERS: [Tier; 3] = [Tier::A, Tier::B, Tier::C];

impl Tier {
    fn index(self) -> usize { self as usize - 0x21 }
    pub fn bins(self) -> i32 { 256 << self.index() }
    pub fn bits(self) -> usize { 9 + 2*self.index() }
    pub fn len(self) -> usize { [47,50,54][self.index()] }
}

fn norm2(q: &[f32]) -> f64 { q.iter().map(|&x| f64::from(x).powi(2)).sum() }

impl Frame {
    pub fn check(&self) -> Result<(),Error> {
        for part in &self.parts {
            if part[..3].iter().any(|x| !x.is_finite() || x.abs()>1e6) {
                return Err(Error::World);
            }
            let sq = norm2(&part[3..]);
            if !sq.is_finite() || (sq-1.).abs()>0.01 {return Err(Error::Rotation)}
        }
        Ok(())
    }
    pub fn read(data: &[u8]) -> Result<Self,Error> {
        if data.len()!=100 {return Err(Error::Length)}
        let mut f = Frame {
            seq: u64::from_le_bytes(data[..8].try_into().unwrap()),
            micros: u64::from_le_bytes(data[8..16].try_into().unwrap()),
            parts: [[0.;7];3],
        };
        for (v,b) in f.parts.iter_mut().flatten().zip(data[16..].chunks_exact(4)) {
            *v = f32::from_le_bytes(b.try_into().unwrap());
        }
        f.check()?;
        Ok(f)
    }
    pub fn raw(&self) -> [u8;100] {
        let mut data = [0;100];
        data[..8].copy_from_slice(&self.seq.to_le_bytes());
        data[8..16].copy_from_slice(&self.micros.to_le_bytes());
        for (&v,b) in self.parts.iter().flatten().zip(data[16..].chunks_exact_mut(4)) {
            b.copy_from_slice(&v.to_le_bytes());
        }
        data
    }
}

impl Anchor {
    fn check(self) -> Result<(),Error> {
        if self.slot>=10_000 || self.metres.iter().any(|x| !(-1_000_000..=1_000_000).contains(x)) {
            return Err(Error::Binding)
        }
        Ok(())
    }
    fn key(self, tag: u8) -> [u8;7] {
        let mut b = [tag;7];
        b[1..3].copy_from_slice(&self.slot.to_le_bytes());
        b[3..].copy_from_slice(&self.epoch.to_le_bytes());
        b
    }
    pub fn announce(self) -> Result<[u8;19],Error> {
        self.check()?;
        let mut data = [0;19];
        data[..7].copy_from_slice(&self.key(0x2a));
        for (&v,b) in self.metres.iter().zip(data[7..].chunks_exact_mut(4)) {
            b.copy_from_slice(&v.to_le_bytes());
        }
        Ok(data)
    }
    pub fn parse(data: &[u8]) -> Result<Self,Error> {
        if data.len()!=19 {return Err(Error::Length)}
        if data[0]!=0x2a {return Err(Error::Tag)}
        let mut anchor = Anchor {
            slot: u16::from_le_bytes(data[1..3].try_into().unwrap()),
            epoch: u32::from_le_bytes(data[3..7].try_into().unwrap()),
            metres: [0;3],
        };
        for (v,b) in anchor.metres.iter_mut().zip(data[7..].chunks_exact(4)) {
            *v = i32::from_le_bytes(b.try_into().unwrap());
        }
        anchor.check()?;
        Ok(anchor)
    }
    pub fn receipt(self) -> [u8;7] { self.key(0x2b) }
}

fn put(buf: &mut [u8], at: &mut usize, value: u32, width: usize) {
    debug_assert!(value < (1 << width));
    for bit in 0..width {
        buf[*at/8] |= ((value>>bit & 1) as u8) << (*at%8);
        *at += 1;
    }
}

fn take(buf: &[u8], at: &mut usize, width: usize) -> u32 {
    let mut value = 0;
    for bit in 0..width {
        value |= u32::from(buf[*at/8] >> (*at%8) & 1) << bit;
        *at += 1;
    }
    value
}

pub fn pack(f: &Frame, a: Anchor, t: Tier, out: &mut [u8]) -> Result<(),Error> {
    if out.len()!=t.len() {return Err(Error::Length)}
    f.check()?;
    a.check()?;
    let scale = t.bins();
    let mut cell = [0;3];
    let mut p = 23*8;
    let mut bytes = [0u8;54];
    bytes[..7].copy_from_slice(&a.key(t as u8));
    bytes[7..23].copy_from_slice(&f.raw()[..16]);
    let radix = (4*scale+1) as u128;
    let mut hands = 0u128;
    for (i,v) in f.parts.iter().enumerate() {
        for k in 0..3 {
            let x = f64::from(v[k]);
            let ix = (x*f64::from(scale)).floor() as i32;
            if i==0 {
                cell[k] = ix;
                let n = ix - a.metres[k]*scale + 32*scale;
                if !(0..64*scale).contains(&n) {return Err(Error::Rebase)}
                put(&mut bytes,&mut p,n as u32,14+t.index());
            } else {
                let n = ix-cell[k]+2*scale;
                if (x-f64::from(f.parts[0][k])).abs()>2. || !(0..=4*scale).contains(&n) {
                    return Err(Error::Reach)
                }
                hands = hands*radix+n as u128;
            }
        }
    }
    // Six base-(4*scale+1) digits need just one more bit collectively.
    for _ in 0..6 {
        let width = 10+t.index();
        put(&mut bytes,&mut p,(hands & ((1<<width)-1)) as u32,width);
        hands >>= width;
    }
    debug_assert!(hands<=1);
    bytes[0] |= (hands as u8)<<7;
    for v in &f.parts {
        let q = &v[3..];
        let mut biggest = 0;
        for j in 1..4 {
            if q[j].abs()>q[biggest].abs() {biggest=j}
        }
        put(&mut bytes,&mut p,biggest as u32,2);
        let scale = f64::from(q[biggest].signum())/norm2(q).sqrt();
        for (j,&x) in q.iter().enumerate() {
            if j==biggest {continue}
            let y = f64::from(x)*scale;
            let value = ((y/R+1.)*0.5*((1<<t.bits())-1) as f64).round() as u32;
            put(&mut bytes,&mut p,value,t.bits());
        }
    }
    debug_assert_eq!((p+7)/8,out.len());
    out.copy_from_slice(&bytes[..t.len()]);
    Ok(())
}

fn centre(ix: i32, scale: i32) -> Result<f32,Error> {
    let lo = f64::from(ix)/f64::from(scale);
    let mid = lo + 0.5/f64::from(scale);
    if f64::from(mid as f32)==mid {return Ok(mid as f32)}
    // At coarse f32 spacing the only possible input in this bin is its left endpoint.
    if f64::from(lo as f32)==lo {Ok(lo as f32)} else {Err(Error::Code)}
}

pub fn unpack(data: &[u8], a: Anchor) -> Result<(Tier,Frame),Error> {
    let tag = *data.first().ok_or(Error::Length)?;
    let t = TIERS.into_iter().find(|&x| x as u8==(tag&127)).ok_or(Error::Tag)?;
    if data.len()!=t.len() {return Err(Error::Length)}
    a.check()?;
    if data[..7]!=a.key(tag) {return Err(Error::Binding)}
    let mut f = Frame {
        seq: u64::from_le_bytes(data[7..15].try_into().unwrap()),
        micros: u64::from_le_bytes(data[15..23].try_into().unwrap()),
        parts: [[0.;7];3],
    };
    let mut p = 23*8;
    let scale = t.bins();
    let mut cell = [0;3];
    for k in 0..3 {
        let n = take(data,&mut p,14+t.index()) as i32;
        cell[k] = n+a.metres[k]*scale-32*scale;
        f.parts[0][k] = centre(cell[k],scale)?;
    }
    let width = 10+t.index();
    let mut hands = u128::from(tag>>7) << (6*width);
    for j in 0..6 {
        hands |= u128::from(take(data,&mut p,width)) << (j*width);
    }
    let radix = (4*scale+1) as u128;
    for j in (0..6).rev() {
        let ix = cell[j%3]+(hands%radix) as i32-2*scale;
        hands /= radix;
        f.parts[1+j/3][j%3] = centre(ix,scale)?;
    }
    if hands!=0 {return Err(Error::Code)}
    for v in &mut f.parts {
        let biggest = take(data,&mut p,2) as usize;
        let mut sum = 0.;
        let m = ((1<<t.bits())-1) as f64;
        for j in 0..4 {
            if biggest==j {continue}
            let y = R*(2.*f64::from(take(data,&mut p,t.bits()))/m - 1.);
            sum += y*y;
            v[3+j] = y as f32;
        }
        let h = R/m;
        if sum>0.75+3.*h+3.*h*h+1e-14 {return Err(Error::Rotation)}
        v[3+biggest] = (1.-sum).sqrt() as f32;
    }
    let padding = data.len()*8-p;
    if take(data,&mut p,padding)!=0 {
        return Err(Error::Padding)
    }
    f.check()?;
    Ok((t,f))
}

#[cfg(test)]
mod tests {
    use super::*;
    const ORIGIN: Anchor = Anchor {slot:9999,epoch:300,metres:[0,0,0]};
    const F: Frame = Frame {
        seq:u64::MAX, micros:0xfedcba9876543210,
        parts: [
            [-32.,0.,31.9999, 0.,0.,0.,-1.],
            [-34.,2.,31.9999, 0.5,-0.5,0.5,0.5],
            [-30.,-2.,31.9999, -0.5,0.5,-0.5,-0.5],
        ]
    };
    fn encode(f: &Frame,t: Tier) -> Vec<u8> {
        let mut b = vec![0;t.len()];
        pack(f,ORIGIN,t,&mut b).unwrap();
        b
    }
    #[test]
    fn exact_clock_and_sign() {
        assert_eq!(Frame::read(&F.raw()),Ok(F));
        for t in TIERS {
            let b = encode(&F,t);
            let (tier,g) = unpack(&b,ORIGIN).unwrap();
            assert_eq!((tier,g.seq,g.micros),(t,F.seq,F.micros));
            let mut flipped = F;
            for v in &mut flipped.parts {
                for x in &mut v[3..] {*x = -*x}
            }
            assert_eq!(encode(&flipped,t),b);
            assert_eq!(g.parts[1][3..],g.parts[2][3..]);
            for (v,w) in F.parts.iter().zip(g.parts) {
                for j in 0..3 {
                    assert!((v[j]-w[j]).abs() <= 0.5/t.bins() as f32);
                }
            }
        }
    }
    #[test]
    fn both_endpoints_and_extra_bit() {
        for t in TIERS {
            for sign in [-1.,1.] {
                let mut f=F;
                f.parts[0][..3].fill(0.);
                for v in &mut f.parts[1..] {v[..3].fill(2.*sign)}
                let b=encode(&f,t);
                assert_eq!(b[0]>>7,u8::from(sign>0.));
                let (_,g)=unpack(&b,ORIGIN).unwrap();
                for v in &g.parts[1..] {
                    for &x in &v[..3] {assert_eq!(x,2.*sign+0.5/t.bins() as f32)}
                }
            }
        }
    }
    #[test]
    fn binary_grid_covers_f32_spacing_changes() {
        for t in TIERS {
            for sign in [-1.,1.] {
                for e in 0..20 {
                    let centre_bits = (sign*2f32.powi(e)).to_bits();
                    for offset in -200i32..=200 {
                        let x = f32::from_bits((i64::from(centre_bits)+i64::from(offset)) as u32);
                        let bin = (f64::from(x)*f64::from(t.bins())).floor() as i32;
                        let y = centre(bin,t.bins()).unwrap();
                        assert!((x-y).abs()<=0.5/t.bins() as f32);
                    }
                }
            }
        }
    }
    #[test]
    fn origin_change_is_explicit() {
        let new = Anchor {epoch:301,metres:[32,12,-7],..ORIGIN};
        assert_eq!(Anchor::parse(&new.announce().unwrap()),Ok(new));
        assert_ne!(new.receipt(),ORIGIN.receipt());
        assert_eq!(unpack(&encode(&F,Tier::A),new),Err(Error::Binding));
        let mut f = F;
        for v in &mut f.parts {v[..3].copy_from_slice(&[32.,1.,0.])}
        let mut data = [7;50];
        assert_eq!(pack(&f,ORIGIN,Tier::B,&mut data),Err(Error::Rebase));
        assert_eq!(data,[7;50]);
        pack(&f,new,Tier::B,&mut data).unwrap();
        assert_eq!(unpack(&data,ORIGIN),Err(Error::Binding));
        assert!(unpack(&data,new).is_ok());
        let bad = Anchor {metres:[i32::MIN,0,0],..new};
        assert!(bad.announce().is_err());
        assert_eq!(unpack(&data,bad),Err(Error::Binding));
    }
    #[test]
    fn reject_invalid_samples() {
        for (part,k,x,e) in [(1,0,-34.1,Error::Reach),(2,1,f32::INFINITY,Error::World),
                (0,1,1_000_001.,Error::World),(0,4,f32::NAN,Error::Rotation),
                (0,6,0.99,Error::Rotation),(0,6,1.01,Error::Rotation)] {
            let mut f = F;
            f.parts[part][k]=x;
            assert_eq!(pack(&f,ORIGIN,Tier::B,&mut [0;50]),Err(e));
        }
        assert_eq!(Frame::read(&F.raw()[..99]),Err(Error::Length));
        assert_eq!(pack(&F,ORIGIN,Tier::A,&mut [0;50]),Err(Error::Length));
    }
    #[test]
    fn malformed_wire() {
        for t in TIERS {
            let b = encode(&F,t);
            for n in 0..b.len() {assert!(unpack(&b[..n],ORIGIN).is_err())}
            for (i,x,e) in [(0,0,Error::Tag),(1,0,Error::Binding),(4,3,Error::Binding)] {
                let mut bad = b.clone();
                bad[i] = x;
                assert_eq!(unpack(&bad,ORIGIN),Err(e));
            }
            let mut bad = b.clone();
            bad[0] |= 128;
            let mut bpos = 23*8 + 3*(14+t.index());
            for _ in 0..6 {put(&mut bad,&mut bpos,(1<<(10+t.index()))-1,10+t.index())}
            assert_eq!(unpack(&bad,ORIGIN),Err(Error::Code));
            if t!=Tier::B {
                let mut bad = b.clone();
                *bad.last_mut().unwrap() |= 0x80;
                assert_eq!(unpack(&bad,ORIGIN),Err(Error::Padding));
            }
            let mut bad = b;
            let mut bit = 23*8+102+9*t.index()+2;
            for _ in 0..3 {put(&mut bad,&mut bit,(1<<t.bits())-1,t.bits())}
            assert_eq!(unpack(&bad,ORIGIN),Err(Error::Rotation));
        }
    }
}
