//! Experimental position-only datagrams for a pre-authorised, fixed roster.
//! The caller supplies a trusted epoch, slot assignment, sampling calendar
//! and per-slot coordinate origin. No authentication or clock synchronisation.
//! A malformed datagram cannot partially advance application state.
use std::collections::HashMap;

pub const HEADER: usize = 12;
pub const LIMIT: usize = 1200;
pub const LOCAL: u16 = 10_000;
pub const STEP: i32 = 2_000; // micrometres
pub const HALF: i32 = 32_000_000;
pub const REACH: i32 = 2_000_000;
pub type Pose = [i32; 9]; // x,y,z of head, left, right, all in the same local frame

#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub enum Format { Raw, Compact }

impl Format {
    pub fn width(self) -> usize {
        match self { Self::Raw => 38, Self::Compact => 16 }
    }
}

#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub enum Error {
    OutsideCell, OutOfReach, Reserved, Length, Version, Epoch, Roster, Order, Stale,
}

fn check_pose(p: &Pose) -> Result<(),Error> {
    if p[..3].iter().any(|&v| !(-HALF..HALF).contains(&v)) {
        return Err(Error::OutsideCell);
    }
    for i in 3..9 {
        if p[i].abs_diff(p[i%3]) > REACH as u32 {return Err(Error::OutOfReach);}
    }
    Ok(())
}

/// Quantize each coordinate separately before subtracting the head bin.
/// This avoids adding head and offset rounding errors together.
pub fn pack(p: &Pose) -> Result<[u8;14],Error> {
    check_pose(p)?;
    let grid = p.map(|x| x.div_euclid(STEP));
    let mut bits = 0u128;
    for i in 0..3 {
        bits |= ((grid[i]+16_000) as u128) << (15*i);
    }
    for i in 3..9 {
        let offset = grid[i]-grid[i%3]+1_000;
        bits |= (offset as u128) << (45+11*(i-3));
    }
    Ok(bits.to_le_bytes()[..14].try_into().unwrap())
}

pub fn unpack(p: &[u8;14]) -> Result<Pose,Error> {
    let mut buf = [0u8;16];
    buf[..14].copy_from_slice(p);
    let bits = u128::from_le_bytes(buf);
    if bits >> 111 != 0 {return Err(Error::Reserved);}
    let mut grid = [0;9];
    for i in 0..3 {
        grid[i] = ((bits >> (15*i)) & 32767) as i32-16_000;
    }
    for i in 3..9 {
        let bin = ((bits >> (45+11*(i-3))) & 2047) as i32;
        grid[i] = grid[i%3]+bin-1_000;
    }
    let result = grid.map(|v| v*STEP+STEP/2);
    check_pose(&result)?;
    Ok(result)
}

#[derive(Clone,Copy,Debug,Eq,PartialEq)]
pub struct Record { pub slot: u16, pub pose: Pose }

/// The caller reuses the output buffer. Only a returned slice is a datagram.
pub fn encode<'a>(kind: Format, epoch: u32, tick: u32, records: &[Record],
                  dst: &'a mut [u8;LIMIT]) -> Result<&'a [u8],Error> {
    let width = kind.width();
    if records.is_empty() || records.len() > (LIMIT-HEADER)/width {return Err(Error::Length);}
    let n = HEADER+records.len()*width;
    dst[..4].copy_from_slice(&[b'O',b'P',1,kind as u8]);
    dst[4..8].copy_from_slice(&epoch.to_le_bytes());
    dst[8..12].copy_from_slice(&tick.to_le_bytes());
    let mut last = None;
    for (r,field) in records.iter().zip(dst[HEADER..n].chunks_exact_mut(width)) {
        if r.slot >= LOCAL {return Err(Error::Roster);}
        if last >= Some(r.slot) {return Err(Error::Order);}
        last = Some(r.slot);
        field[..2].copy_from_slice(&r.slot.to_le_bytes());
        match kind {
            Format::Raw => {
                check_pose(&r.pose)?;
                for (chunk,v) in field[2..].chunks_exact_mut(4).zip(r.pose) {
                    chunk.copy_from_slice(&v.to_le_bytes());
                }
            }
            Format::Compact => field[2..].copy_from_slice(&pack(&r.pose)?),
        }
    }
    Ok(&dst[..n])
}

/// One decoder per trusted group. Slots must match the full registered roster.
/// Advance the epoch before wrapping the tick counter or changing any binding.
pub struct Group {
    epoch: u32,
    format: Format,
    slots: Vec<u16>,
    last: Option<u32>,
    scratch: Vec<Record>,
}

impl Group {
    pub fn new(epoch: u32, format: Format, slots: Vec<u16>) -> Result<Self,Error> {
        if slots.is_empty() || slots.len() > (LIMIT-HEADER)/format.width()
            || *slots.last().unwrap() >= LOCAL || slots.windows(2).any(|x| x[0]>=x[1])
        {return Err(Error::Roster);}
        Ok(Self {epoch,format,last:None,scratch:Vec::with_capacity(slots.len()),slots})
    }

    pub fn read(&mut self, data: &[u8]) -> Result<(u32,&[Record]),Error> {
        let width = self.format.width();
        if data.len() != HEADER+width*self.slots.len() {return Err(Error::Length);}
        if data[..4] != [b'O',b'P',1,self.format as u8] {return Err(Error::Version);}
        let epoch = u32::from_le_bytes(data[4..8].try_into().unwrap());
        let tick = u32::from_le_bytes(data[8..12].try_into().unwrap());
        if epoch != self.epoch {return Err(Error::Epoch);}
        if self.last >= Some(tick) {return Err(Error::Stale);}
        self.scratch.clear();
        for (&slot,field) in self.slots.iter().zip(data[HEADER..].chunks_exact(width)) {
            if slot != u16::from_le_bytes(field[..2].try_into().unwrap()) {return Err(Error::Roster);}
            let pose = match self.format {
                Format::Compact => unpack(field[2..].try_into().unwrap())?,
                Format::Raw => {
                    let mut pose = [0;9];
                    for (v,bytes) in pose.iter_mut().zip(field[2..].chunks_exact(4)) {
                        *v = i32::from_le_bytes(bytes.try_into().unwrap());
                    }
                    check_pose(&pose)?;
                    pose
                }
            };
            self.scratch.push(Record {slot,pose});
        }
        self.last = Some(tick);
        Ok((tick,&self.scratch))
    }
}

/// Compress a fixed sorted set of distinct send slots into stable groups.
/// Equal keys must mean the same receiver, permission scope and sample phase.
/// No silent reassignment on error. Full group capacity is reserved even if
/// the final datagram contains fewer positions.
pub fn partition(keys: &[u32], g: usize) -> Result<Vec<Vec<u16>>,Error> {
    if g == 0 || g > (LIMIT-HEADER)/Format::Compact.width() || keys.len() > LOCAL as usize {
        return Err(Error::Length);
    }
    let mut index = HashMap::new();
    let mut groups: Vec<Vec<u16>> = Vec::new();
    for (slot,&key) in keys.iter().enumerate() {
        let idx = index.entry(key).or_insert_with(|| {
            groups.push(Vec::with_capacity(g));
            groups.len()-1
        });
        if groups[*idx].len() == g {
            *idx = groups.len();
            groups.push(Vec::with_capacity(g));
        }
        groups[*idx].push(slot as u16);
    }
    Ok(groups)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn frame(h: i32, reach: i32) -> Pose {
        [h,h,h,h+reach,h+reach,h+reach,h-reach,h-reach,h-reach]
    }

    #[test]
    fn whole_domain_axis_endpoints() {
        for h in -16_000..16_000 {
            for rem in [0,1,999,1000,1999] {
                let p = frame(h*STEP+rem,REACH);
                let decoded = unpack(&pack(&p).unwrap()).unwrap();
                assert!(decoded.iter().zip(p).all(|(v,x)| v.abs_diff(x) <= 1_000));
                assert_eq!(pack(&decoded),pack(&p));
            }
        }
        assert_eq!(pack(&frame(HALF,0)),Err(Error::OutsideCell));
        assert_eq!(pack(&frame(-HALF-1,0)),Err(Error::OutsideCell));
        assert_eq!(pack(&frame(0,REACH+1)),Err(Error::OutOfReach));
        let mut extreme = frame(10,0);
        extreme[6] = i32::MIN;
        assert_eq!(pack(&extreme),Err(Error::OutOfReach));
    }

    #[test]
    fn independent_axes_and_holes() {
        let mut seed = 25u64;
        let mut draw = |n| {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
            ((seed>>32) as u32 % n) as i32
        };
        for _ in 0..100_000 {
            let mut p = [0;9];
            for i in 0..9 {
                p[i] = if i < 3 {draw(64_000_000)-HALF}
                       else {p[i%3]+draw(4_000_001)-REACH};
            }
            let decoded = unpack(&pack(&p).unwrap()).unwrap();
            assert!(decoded.iter().zip(p).all(|(v,x)| v.abs_diff(x) <= 1_000));
        }
        let field = |value: u128| <[u8;14]>::try_from(&value.to_le_bytes()[..14]).unwrap();
        assert_eq!(unpack(&field(1<<111)),Err(Error::Reserved));
        assert_eq!(unpack(&field(32000<<30)),Err(Error::OutsideCell));
        assert_eq!(unpack(&field(2001<<45)),Err(Error::OutOfReach));
    }

    #[test]
    fn validation_precedes_publication() {
        let mut storage = [0;LIMIT];
        let records = [Record{slot:3,pose:frame(-1,REACH)},Record{slot:9999,pose:frame(1,10)}];
        for kind in [Format::Raw,Format::Compact] {
            let mut rx = Group::new(7,kind,vec![3,9999]).unwrap();
            let d = encode(kind,7,9,&records,&mut storage).unwrap().to_vec();
            for len in 0..d.len() {assert_eq!(rx.read(&d[..len]),Err(Error::Length));}
            for (i,err) in [(3,Error::Version),(4,Error::Epoch),(HEADER+kind.width(),Error::Roster)] {
                let mut copy = d.clone();
                copy[i] ^= 1;
                assert_eq!(rx.read(&copy),Err(err));
            }
            assert_eq!(rx.read(&d).unwrap().0,9);
            assert_eq!(rx.read(&d),Err(Error::Stale));
            let later = encode(kind,7,12,&records,&mut storage).unwrap();
            assert_eq!(rx.read(later).unwrap().0,12);
            assert_eq!(rx.read(&d),Err(Error::Stale));
            assert_eq!(Group::new(8,kind,vec![3,9999]).unwrap().read(&d),Err(Error::Epoch));
        }
        assert_eq!(encode(Format::Compact,0,0,&[records[0];2],&mut storage),Err(Error::Order));
        assert_eq!(encode(Format::Compact,0,0,&[records[0];75],&mut storage),Err(Error::Length));
    }

    #[test]
    fn groups_never_cross_a_key() {
        let keys = [2,1,1,2,2,1];
        assert_eq!(partition(&keys,2).unwrap(),[[0,3].as_slice(),&[1,2],&[4],&[5]]);
        assert_eq!(partition(&keys,0),Err(Error::Length));
        assert_eq!(partition(&keys,75),Err(Error::Length));
        for &(g,d,number) in &[(3,1994,4662),(8,378,1580),(9,326,1400)] {
            let mut keys: Vec<u32> = (0..d).collect();
            keys.resize(10000,0);
            let groups = partition(&keys,g).unwrap();
            assert_eq!(groups.len(),number);
            assert!(groups.iter().all(|v| v.len()<=g && v.iter().all(|&i|keys[i as usize]==keys[v[0] as usize])));
        }
    }
}
