//! Read-only friend slot lookup, with a fixed colour rotation and a common epoch.
//! Times are nanoseconds since the shared schedule started. No system clock,
//! heap allocation on lookup, networking, or assumption that a slot was used.
const MS: u64 = 1_000_000;
const SERIAL: u64 = 1_280; // 160 bytes at 1 Gbit/s

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Error {
    BadTable,
    GapTooLarge,
    UnknownColour,
    ClockOverflow,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Opportunity {
    pub start: u64,
    pub finish: u64,
}

pub struct Calendar {
    prefix: Vec<u64>,
    colours: u64,
    length: u64,
    per_cycle: u64,
}

impl Calendar {
    /// Checks the friend part only. Head and tail need a separate joint proof.
    pub fn new(slots: &[u16], colours: u16, delay_ms: u8) -> Result<Self, Error> {
        if !matches!(slots.len(), 500 | 1000) || colours == 0 || delay_ms > 1 {
            return Err(Error::BadTable);
        }
        let mut prefix = Vec::with_capacity(slots.len()+1);
        prefix.push(0);
        let mut per_cycle = 0;
        for &q in slots {
            if u64::from(q)*SERIAL > MS {
                return Err(Error::BadTable);
            }
            per_cycle += u64::from(q);
            prefix.push(per_cycle);
        }
        let colours = u64::from(colours);
        let width = 8 - usize::from(delay_ms);
        for start in 0..slots.len() {
            let count: u64 = (start..start+width)
                .map(|x| u64::from(slots[x % slots.len()])).sum();
            if count <= colours {
                return Err(Error::GapTooLarge);
            }
        }
        Ok(Self { prefix, colours, length: slots.len() as u64 * MS, per_cycle })
    }

    /// First whole opportunity for a reserved flow after the packet becomes ready.
    /// A call exactly at a slot boundary can still use that slot in this model.
    pub fn next(&self, ready: u64, colour: u16) -> Result<Opportunity, Error> {
        let colour = u64::from(colour);
        if colour >= self.colours {
            return Err(Error::UnknownColour);
        }
        let cycle = ready / self.length;
        let ms = ((ready % self.length)/MS) as usize;
        let skipped = (ready % MS + SERIAL-1)/SERIAL;
        let local = (self.prefix[ms]+skipped).min(self.prefix[ms+1]);
        let first = cycle*self.per_cycle + local; // at most ready / SERIAL + 1
        let ordinal = first + (colour+self.colours-first%self.colours)%self.colours;
        let rank = ordinal%self.per_cycle;
        let i = self.prefix.partition_point(|&t| t <= rank) - 1;
        let within = i as u64*MS + (rank-self.prefix[i])*SERIAL;
        let start = (ordinal/self.per_cycle).checked_mul(self.length)
            .and_then(|base| base.checked_add(within)).ok_or(Error::ClockOverflow)?;
        let finish = start.checked_add(SERIAL).ok_or(Error::ClockOverflow)?;
        Ok(Opportunity { start, finish })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserves_colour_across_cycles_and_skips_empty_ms() {
        let slots: Vec<u16> = (0..500).map(|i| if i%2 == 0 { 1 } else { 0 }).collect();
        let c = Calendar::new(&slots, 3, 0).unwrap();
        assert_eq!(c.next(0,0).unwrap().start,0);
        assert_eq!(c.next(1,0).unwrap().start,6*MS);
        assert_eq!(c.next(499*MS,1).unwrap().start,500*MS);
        assert_eq!(c.next(500*MS,0).unwrap().start,504*MS);
        assert_eq!(c.next(0,3),Err(Error::UnknownColour));
        assert_eq!(c.next(u64::MAX,1),Err(Error::ClockOverflow));
        assert!(matches!(Calendar::new(&slots,3,1),Err(Error::GapTooLarge)));
        assert!(matches!(Calendar::new(&[782;500],1,0),Err(Error::BadTable)));
    }

    #[test]
    fn compare_all_opportunities_with_direct_enumeration() {
        // Read just the integer arrays in this fixed test fixture, not external input.
        let rows = include_str!("port-slots.jsonl").lines();
        let mut total = 0;
        for row in rows {
            let number = |key: &str| -> u16 {
                row.split_once(key).unwrap().1.split(',').next().unwrap().parse().unwrap()
            };
            let k = number("\"k\":");
            let delay = number("\"delay\":") as u8;
            let slots: Vec<u16> = row.split_once('[').unwrap().1.split_once(']').unwrap().0
                .split(',').map(|s| s.parse().unwrap()).collect();
            let c = Calendar::new(&slots,k,delay).unwrap();
            let starts: Vec<_> = slots.iter().enumerate().flat_map(|(t,&q)| {
                (0..q).map(move |j| t as u64*MS+u64::from(j)*SERIAL)
            }).collect();
            for (i,&start) in starts.iter().enumerate() {
                let colour = (i%usize::from(k)) as u16;
                let j = i+usize::from(k);
                let expected = starts[j%starts.len()] + (j/starts.len()) as u64*c.length;
                assert_eq!(c.next(start,colour).unwrap().start,start);
                let next = c.next(start+1,colour).unwrap();
                assert_eq!(next.start,expected);
                assert!(next.finish-start <= (8-u64::from(delay))*MS);
            }
            total += starts.len();
        }
        assert_eq!(total, 467769+462667+383698+378910+149644+142501+51577+32224);
    }
}
