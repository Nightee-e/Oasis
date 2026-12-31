//! A single nominal ownership boundary, independent of the local activation.
//! Both layouts, the clock, roster, gates and permission history must already
//! have been agreed. No on-wire timestamp or existing grant is rewritten.
#[path = "nested_calendar.rs"]
pub mod calendar;
use calendar::{Nested,Request};

const PERIOD:u64 = 9000;

pub struct Tables<'a> {
    pub old: &'a [u8],
    pub nested: &'a [u8],
    pub phase: &'a [u8],
    pub slots: &'a [u8],
    pub carry: &'a [u16],
    pub lag: &'a [u8],
}

#[derive(Clone, Copy)]
pub struct Window {
    pub first:u64,
    pub owner:u64,
    pub last:u64,
}

pub struct Switch<'a> {
    layouts: [Nested<'a>;2],
    versions: [u64;2],
    window: Window,
}

pub struct Active<'s,'a> {
    switch: &'s Switch<'a>,
    local: u64,
}

impl<'a> Switch<'a> {
    pub fn prepare(t:&Tables<'a>,versions:[u64;2],reverse:bool,w:Window)
        -> Result<Self,&'static str>
    {
        if versions[0]==versions[1] {return Err("ambiguous version")}
        if w.first>w.owner || w.owner>w.last || w.last-w.first>PERIOD {
            return Err("window");
        }
        let old=Nested::new(versions[usize::from(reverse)],t.old,t.old,t.phase,t.slots,t.carry,t.lag)?;
        let new=Nested::new(versions[usize::from(!reverse)],t.old,t.nested,t.phase,t.slots,t.carry,t.lag)?;
        // Lift the boundary into steady state, including wrapped appointments.
        let center=2*PERIOD+w.owner%PERIOD;
        let lo=center-(w.owner-w.first);
        let hi=center+(w.last-w.owner);
        for tick in lo..hi.max(center+63) {
            let count=t.slots[(tick%PERIOD) as usize];
            for k in 0..count {
                let a=old.request(0,tick,k);
                let b=new.request(0,tick,k);
                // The synthetic matching depends only on the group. Comparing
                // the group and its absolute generation suffices for all ports.
                if a.map(|r|(r.pair.group,r.nominal))==b.map(|r|(r.pair.group,r.nominal)) {
                    continue;
                }
                if tick<hi {return Err("activation changes routing")}
                if tick>=center && [a,b].iter().flatten().any(|r|r.nominal<center) {
                    return Err("straddling appointment");
                }
            }
        }
        let layouts=if reverse {[new,old]} else {[old,new]};
        Ok(Self{layouts,versions,window:w})
    }

    pub fn activate(&self,local:u64)->Result<Active<'_,'a>,&'static str> {
        if !(self.window.first..=self.window.last).contains(&local) {
            return Err("activation outside window");
        }
        Ok(Active{switch:self,local})
    }

    pub fn layout(&self,after:bool)->&Nested<'a> {
        &self.layouts[usize::from(after)]
    }
}

impl Active<'_,'_> {
    pub fn request(&self,source:u32,tick:u64,k:u8)->Option<Request> {
        // The local clock chooses storage. The agreed nominal boundary
        // chooses the request version before the caller looks up a grant.
        let mut req=self.switch.layout(tick>=self.local).request(source,tick,k)?;
        let epoch=usize::from(req.nominal>=self.switch.window.owner);
        req.version=self.switch.versions[epoch];
        Some(req)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn invalid_parameters_before_lookup() {
        let t=Tables{old:&[],nested:&[],phase:&[],slots:&[],carry:&[],lag:&[]};
        for w in [Window{first:9,owner:8,last:10},Window{first:0,owner:3,last:2},
                  Window{first:0,owner:3,last:u64::MAX}] {
            assert!(matches!(Switch::prepare(&t,[1,2],false,w),Err("window")));
        }
        let w=Window{first:0,owner:0,last:0};
        assert!(matches!(Switch::prepare(&t,[3,3],true,w),Err("ambiguous version")));
    }
}
