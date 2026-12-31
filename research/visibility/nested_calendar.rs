//! Synthetic one-room roster, split into equal halves. This reader consumes
//! an already agreed immutable version. It neither authenticates peers nor
//! infers permission from a synthetic seat number.
#[path = "shared_calendar.rs"]
mod shared_calendar;
use shared_calendar::{Calendar, GROUPS, JOBS, TICKS};

pub const HALF: u32 = 500_000;
pub const REGIONS: u32 = 2 * HALF;
pub const LANES: u64 = 8;
pub const SEATS: u64 = REGIONS as u64 * GROUPS as u64 * LANES;
const B: u32 = 13888;
const FEE: u32 = 596;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Pair {
    pub left: u32,
    pub right: u32,
    pub group: u16,
}

pub fn partner(source: u32, group: u16) -> Option<u32> {
    let g = u32::from(group);
    if source >= REGIONS || g >= GROUPS as u32 {
        return None;
    }
    Some(if source < HALF {
        HALF + (source + g) % HALF
    } else {
        (source - g) % HALF
    })
}

pub fn paired_seat(seat: u64) -> Option<u64> {
    if seat >= SEATS {
        return None;
    }
    let width = GROUPS as u64 * LANES;
    let group = (seat % width / LANES) as u16;
    let dst = partner((seat / width) as u32, group)?;
    Some(u64::from(dst) * width + seat % width)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Class {
    Required,
    Optional,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Request {
    pub version: u64,
    pub source: u32,
    pub pair: Pair,
    pub nominal: u64,
    pub class: Class,
}

/// Supplied by the caller's trusted, current roster and admission layer.
/// Each bit corresponds to one of the eight lanes in this fixed batch.
#[derive(Clone, Copy, Debug)]
pub struct Grant {
    pub request: Request,
    pub send_mask: u8,
    pub receive_mask: u8,
    pub sender_half: bool,
    pub receiver_half: bool,
}

impl Request {
    /// No substitution at an unused opportunity. An all-eight batch with
    /// any missing lane is withheld under this particular packing contract.
    pub fn permitted(&self, grant: &Grant, payload_nominal: u64) -> bool {
        grant.request == *self
            && payload_nominal == self.nominal
            && grant.send_mask == u8::MAX
            && grant.receive_mask == u8::MAX
            && (self.class == Class::Required || (grant.sender_half && grant.receiver_half))
    }
}

pub struct Nested<'a> {
    version: u64,
    inner: Calendar<'a>,
}

fn class(wait: u64) -> Class {
    if wait < 54 {Class::Required} else {Class::Optional}
}

impl<'a> Nested<'a> {
    /// Match the required set to the earlier one-millisecond calendar,
    /// checking every selected subslot against the appropriate byte budget.
    /// Validation of the public traces and version agreement is external.
    pub fn new(version: u64, prior: &[u8], proposed: &'a [u8], phases: &'a [u8],
               slots: &[u8], carry: &[u16], lag: &[u8]) -> Result<Self, &'static str> {
        let old = Calendar::new(prior,phases,slots,lag)?;
        let inner = Calendar::new(proposed,phases,slots,lag)?;
        if carry.len()!=TICKS {return Err("carry length")}
        let mut before = vec![false; JOBS];
        let mut after = vec![false; JOBS];
        for (t,&count) in slots.iter().enumerate() {
            let c = u32::from(carry[t]);
            if c>=320 || c+FEE*u32::from(count)>B {return Err("block")}
            let tick = (t+TICKS) as u64;
            for k in 0..count {
                for (original,table) in [(true,&old),(false,&inner)] {
                    let Some(job) = table.get(tick,k) else {continue};
                    let wait = tick-job.nominal;
                    let end = wait as u32*B+c+FEE*(u32::from(k)+1);
                    let id = (job.nominal as usize%TICKS)/100*GROUPS+usize::from(job.group);
                    if original {
                        if end>54*B {return Err("old deadline")}
                        before[id] = true;
                    } else if class(wait)==Class::Required {
                        if end>54*B {return Err("required deadline")}
                        after[id] = true;
                    } else if end+9*B/2>63*B {
                        return Err("optional deadline");
                    }
                }
            }
        }
        if before!=after {return Err("required set")}
        Ok(Self{version,inner})
    }

    /// Constant-time lookup for a sender. A receiver applies the same
    /// involution to identify the unique allowed source for its port.
    pub fn request(&self,source:u32,tick:u64,k:u8) -> Option<Request> {
        let s = self.inner.get(tick,k)?;
        let peer = partner(source,s.group)?;
        Some(Request {
            version:self.version,
            source,
            pair:Pair{left:source.min(peer),right:source.max(peer),group:s.group},
            nominal:s.nominal,
            class:class(tick-s.nominal),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn addressing_edges_and_direction() {
        assert_eq!(SEATS,10_000_000_000);
        assert_eq!(partner(0,0),Some(HALF));
        assert_eq!(partner(HALF-1,1),Some(HALF));
        assert_eq!(partner(HALF,1),Some(HALF-1));
        assert_eq!(partner(REGIONS,0),None);
        assert_eq!(partner(0,1250),None);
        assert_eq!(paired_seat(SEATS),None);
        for seat in [0,7,9999,4_999_999_999,5_000_000_000,SEATS-1] {
            let peer = paired_seat(seat).unwrap();
            assert_ne!(peer,seat);
            assert_eq!(paired_seat(peer),Some(seat));
        }
    }

    #[test]
    fn neither_endpoint_can_enable_a_bonus_alone() {
        let mut r = Request{version:3,source:1,pair:Pair{left:1,right:HALF+1,group:0},
                            nominal:9001,class:class(54)};
        let mut g = Grant{request:r,send_mask:255,receive_mask:255,
                          sender_half:false,receiver_half:false};
        for a in [false,true] {
            for b in [false,true] {
                g.sender_half=a;g.receiver_half=b;
                assert_eq!(r.permitted(&g,9001),a&&b);
            }
        }
        assert!(!r.permitted(&g,1));
        r.class = class(53);
        assert!(!r.permitted(&g,9001));
        g.request = r;
        g.sender_half = false;
        assert!(r.permitted(&g,9001));
        for lane in 0..8 {
            g.receive_mask=255^(1<<lane);
            assert!(!r.permitted(&g,9001));
        }
        g.receive_mask=255;
        g.send_mask=0;
        assert!(!r.permitted(&g,9001));
        g.send_mask=255;
        g.request.version=4;
        assert!(!r.permitted(&g,9001));
        g.request=r;
        g.request.source=HALF+1;
        assert!(!r.permitted(&g,9001));
    }
    #[test]
    fn independent_layout_choice_can_collide() {
        // First warm subslot of both generated spread calendars.
        assert_eq!(partner(1,673),Some(HALF+674));
        assert_eq!(partner(0,674),Some(HALF+674));
        assert_ne!(partner(0,673),partner(1,673));
    }

    #[test]
    fn load_checks_the_actual_final_byte_and_the_selected_set() {
        let slots = (0..TICKS).map(|t|12+(t%2) as u8).collect::<Vec<_>>();
        let phase = vec![0;GROUPS];
        let bounds = vec![0;JOBS];
        let mut spill = vec![0;TICKS];
        let empty = || {
            let mut x=vec![255;shared_calendar::LEN];
            x[shared_calendar::LEN-1]=15;
            x
        };
        let put = |data:&mut [u8],tick:usize,k:usize,g:u16| {
            let p=slots[..tick].iter().map(|&n|usize::from(n)).sum::<usize>()+k;
            for j in 0..11 {
                let h=11*p+j;
                let mask=1u8<<(h%8);
                if g&(1<<j)!=0 {data[h/8]|=mask} else {data[h/8]&=!mask}
            }
        };
        let mut old=empty();
        put(&mut old,53,0,0);
        let mut proposed=empty();
        put(&mut proposed,51,0,0);
        put(&mut proposed,58,10,1);
        let load = |src:&[u8],dst:&[u8],c:&[u16]| {
            Nested::new(0,src,dst,&phase,&slots,c,&bounds).map(|_|())
        };
        assert!(load(&old,&proposed,&spill).is_ok());
        assert_eq!(load(&old,&empty(),&spill),Err("required set"));
        assert_eq!(load(&proposed,&old,&spill),Err("old deadline"));
        put(&mut proposed,58,11,2);
        assert_eq!(load(&old,&proposed,&spill),Err("optional deadline"));
        spill[0]=320;
        assert_eq!(load(&old,&old,&spill),Err("block"));
    }
}
