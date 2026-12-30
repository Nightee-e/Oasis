//! Constant-time read of a preinstalled, one-second, 90 Hz routing calendar.
//! The caller supplies the verified 645 service table, matching roster and
//! eligibility limits for the same version. No packet may use an idle subslot.
pub const GROUPS: usize = 1250;
pub const TICKS: usize = 9000;
pub const JOBS: usize = 90 * GROUPS;
pub const LEN: usize = (JOBS * 11 + 7) / 8;
const IDLE: u16 = 2047;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Selection {
    pub group: u16,
    pub nominal: u64,
}

pub struct Calendar<'a> {
    table: &'a [u8],
    phases: &'a [u8],
    offsets: Vec<u32>,
}

fn field(data: &[u8], index: usize) -> u16 {
    let bit = 11 * index;
    let i = bit / 8;
    let hi = data.get(i + 2).copied().unwrap_or(0);
    let w = u32::from_le_bytes([data[i], data[i + 1], hi, 0]);
    ((w >> (bit % 8)) & 2047) as u16
}

impl<'a> Calendar<'a> {
    pub fn new(table: &'a [u8], phases: &'a [u8], slots: &[u8], bounds: &[u8])
        -> Result<Self, &'static str>
    {
        if table.len() != LEN || table[LEN-1] >= 16 {return Err("length or padding")}
        if phases.len() != GROUPS || phases.iter().any(|&x| x >= 100) ||
           slots.len() != TICKS || slots.iter().any(|&n| n > 22) ||
           bounds.len() != JOBS || bounds.iter().any(|&d| d >= 63) {
            return Err("input shape");
        }
        let mut offsets = Vec::with_capacity(TICKS + 1);
        let mut seen = vec![false; JOBS];
        let mut ordinal = 0;
        for (t, &n) in slots.iter().enumerate() {
            offsets.push(ordinal as u32);
            if ordinal + n as usize > JOBS {return Err("too many subslots")}
            for _ in 0..n {
                let code = field(table, ordinal);
                ordinal += 1;
                if code == IDLE {continue}
                let g = usize::from(code);
                if g >= GROUPS {return Err("group")}
                let wait = (t + 100 - usize::from(phases[g])) % 100;
                let nominal = (TICKS + t - wait) % TICKS;
                let id = (nominal / 100) * GROUPS + g;
                if wait > 62 || usize::from(bounds[id]) > wait {return Err("window")}
                if seen[id] {return Err("duplicate")}
                seen[id] = true;
            }
        }
        if ordinal != JOBS {return Err("not enough subslots")}
        offsets.push(ordinal as u32);
        Ok(Self {table,phases,offsets})
    }

    /// 'tick' is the service clock shifted by the 1 ms ingress allowance.
    /// No synthetic prior-second payload is created on cold start.
    pub fn get(&self, tick:u64, subslot:u8) -> Option<Selection> {
        let t = (tick % TICKS as u64) as usize;
        let index = self.offsets[t] + u32::from(subslot);
        if index >= self.offsets[t+1] {return None}
        let group = field(self.table, index as usize);
        if group == IDLE {return None}
        let wait = (t+100-usize::from(self.phases[group as usize])) % 100;
        let nominal = tick.checked_sub(wait as u64)?;
        Some(Selection {group,nominal})
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn set(data:&mut [u8],index:usize,value:u16) {
        for j in 0..11 {
            let pos=index*11+j;
            let mask=1<<(pos%8);
            data[pos/8]&=!mask;
            if value & (1<<j)!=0 {data[pos/8]|=mask;}
        }
    }

    #[test]
    fn last_field_padding_and_corruption() {
        let mut data=vec![255u8;LEN];
        data[LEN-1]=15;
        for i in 0..JOBS {set(&mut data,i,(i%GROUPS) as u16);}
        for i in 0..JOBS {assert_eq!(field(&data,i) as usize,i%GROUPS);}
        assert_eq!(LEN,154688);
    }

    #[test]
    fn wrap_missing_and_invalid_records() {
        let mut data=vec![255u8;LEN];
        data[LEN-1]=15;
        set(&mut data,0,4);
        let mut phases=vec![0u8;GROUPS];
        phases[4]=99;
        let slots=(0..TICKS).map(|t|12+(t%2) as u8).collect::<Vec<_>>();
        let mut bounds=vec![0;JOBS];
        let c=Calendar::new(&data,&phases,&slots,&bounds).unwrap();
        assert_eq!(c.get(0,0),None);
        assert_eq!(c.get(9000,0),Some(Selection{group:4,nominal:8999}));
        assert_eq!(c.get(9000,12),None);
        assert_eq!(c.get(9000,1),None);
        bounds[89*GROUPS+4]=2;
        assert!(Calendar::new(&data,&phases,&slots,&bounds).is_err());
        bounds[89*GROUPS+4]=1;
        set(&mut data,1,4);
        assert!(Calendar::new(&data,&phases,&slots,&bounds).is_err());
        set(&mut data,1,1250);
        assert!(Calendar::new(&data,&phases,&slots,&bounds).is_err());
        set(&mut data,1,IDLE);
        data[LEN-1]|=16;
        assert!(Calendar::new(&data,&phases,&slots,&bounds).is_err());
        assert!(Calendar::new(&data[..LEN-1],&phases,&slots,&bounds).is_err());
    }
}
