//! Bounded scheduler for one reserved, authorised, directed region pair.
//! No global queue. The caller supplies *already decoded* arrivals and a byte
//! grant for each successive tick. Identifiers only have meaning in this calendar.
//! A caller must rebind to a new port when the roster changes.
const WINDOW: u64 = 63;
pub const PEAK: usize = 20;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Policy {
    Whole, // An entire charge must fit one tick.
    Fluid, // Byte-divisible relaxation, for measurement only.
}

#[derive(Clone, Copy, Debug)]
pub struct Arrival {
    pub nominal: u64, // gate tick, already shifted by 1 ms
    pub rank: u8,     // index in this tick's registered cohort
    pub bytes: u16,
}

#[derive(Clone, Copy, Default, PartialEq, Eq)]
struct Bucket {
    seen: u32,
    pending: u32,
    left: [u16; PEAK],
}

#[derive(Default, Debug)]
pub struct Step {
    pub expired: u32,
    pub expired_bytes: u32,
    pub rejected: u32,
    pub sent: u16,
    pub finished: u16,
}

#[derive(Clone)]
pub struct Port {
    policy: Policy,
    next: u64,
    // Bit d indicates unserved work sampled d ticks ago.
    ages: u64,
    ring: [Bucket;64],
}

impl Port {
    pub fn new(policy: Policy) -> Self {
        Port {policy,next:0,ages:0,ring:[Bucket::default();64]}
    }

    pub fn tick(&self) -> u64 {self.next}

    /// Move already queued whole charges to the other queue at a tick boundary.
    /// Keep the source's seen bits to prevent duplicate admission.
    #[allow(dead_code)]
    pub fn promote(&mut self, to:&mut Self, mut select:impl FnMut(u64,u8)->bool) {
        assert!(self.tick()==to.tick() && self.policy==Policy::Whole && to.policy==Policy::Whole);
        let mut work=self.ages & ((1<<62)-1);
        while work!=0 {
            let age=work.trailing_zeros();
            let flag=1u64<<age;
            work &= !flag;
            let stamp=self.next-1-u64::from(age);
            let idx=stamp as usize & 63;
            let (src,dst)=(&mut self.ring[idx],&mut to.ring[idx]);
            let mut ranks=src.pending;
            while ranks!=0 {
                let k=ranks.trailing_zeros() as usize;
                let bit=1u32<<k;
                ranks&=!bit;
                if !select(stamp,k as u8) {continue}
                assert_eq!(dst.seen & bit,0);
                dst.seen|=bit;
                dst.pending|=bit;
                dst.left[k]=std::mem::take(&mut src.left[k]);
                src.pending&=!bit;
                to.ages|=flag;
            }
            if src.pending==0 {self.ages&=!flag}
        }
    }
    pub fn same_state(&self, other: &Self) -> bool {
        self.policy==other.policy && self.ages==other.ages &&
        (1..=WINDOW).all(|d|{
            let i = self.next.wrapping_sub(d) as usize & 63;
            let j = other.next.wrapping_sub(d) as usize & 63;
            self.ring[i]==other.ring[j]
        })
    }

    /// The first call is tick 0. Also call when the grant or the arrival batch is empty.
    /// emit receives the selected identifier, the part charged now, and completion.
    /// Order by deadline, breaking ties by registered rank. Never spend future credit.
    pub fn step<I,F>(&mut self, grant:u16, incoming:I, emit:F) -> Step
    where I: IntoIterator<Item=Arrival>, F: FnMut(u64,u8,u16,bool) {
        self.step_ranked(grant,incoming,|_|0,None,emit)
    }

    /// Fixed price and known, immutable calendar only. The second tuple
    /// field counts slots by tick, in units of the first field. The default
    /// path (None) only changes ties and never reorders distinct deadlines.
    pub fn step_ranked<I,R,F>(&mut self, grant:u16, incoming:I, priority:R, safe:Option<(u16,&[u16])>, mut emit:F) -> Step
    where I: IntoIterator<Item=Arrival>, R:Fn(u64)->u32, F:FnMut(u64,u8,u16,bool) {
        let now = self.next;
        if let Some((fee,slots))=safe {
            assert!(self.policy==Policy::Whole && fee>0);
            assert_eq!(slots[now as usize%slots.len()].checked_mul(fee),Some(grant));
        }
        self.next = now.checked_add(1).expect("calendar lifetime exceeded");
        let mut result = Step::default();
        self.ages <<= 1;
        if self.ages & (1<<WINDOW)!=0 {
            self.ages &= !(1<<WINDOW);
            let bucket = &self.ring[(now-WINDOW) as usize & 63];
            result.expired = bucket.pending.count_ones();
            result.expired_bytes = bucket.left.iter().map(|&x|u32::from(x)).sum();
        }
        self.ring[now as usize & 63] = Bucket::default();
        for a in incoming {
            if let Some((fee,_))=safe {assert_eq!(a.bytes,fee);}
            if a.nominal>now || now-a.nominal>=WINDOW || a.rank as usize>=PEAK
                || a.bytes==0 || a.bytes>1500 {
                result.rejected = result.rejected.saturating_add(1);
                continue;
            }
            let bit = 1u32<<a.rank;
            let bucket = &mut self.ring[a.nominal as usize & 63];
            if bucket.seen & bit!=0 {
                result.rejected = result.rejected.saturating_add(1);
                continue;
            }
            bucket.seen |= bit;
            bucket.pending |= bit;
            bucket.left[a.rank as usize] = a.bytes;
            self.ages |= 1<<(now-a.nominal);
        }
        while self.ages!=0 && result.sent<grant {
            let first = 63-self.ages.leading_zeros();
            let mut age=first;
            let mut selected=false;
            if let Some((fee,slots))=safe {
                // A previous miss leaves 60 ticks, two fewer than the usual
                // deadline. Prefer such a batch at most two cohorts ahead.
                for d in (first.saturating_sub(2)..=first).rev() {
                    if self.ages & (1<<d)==0 {continue}
                    let t=now-u64::from(d);
                    if self.ring[t as usize & 63].pending & priority(t)!=0 {
                        if d<first {
                            let until=62-first;
                            let mut room=u32::from((grant-result.sent)/fee);
                            for dt in 1..=until {
                                room+=u32::from(slots[(now as usize+dt as usize)%slots.len()]);
                            }
                            // If a spare slot remains even after counting every
                            // possible earlier job, this packet can be exchanged
                            // into the head of an optimal continuation.
                            let mut earlier=0;
                            for a in d+1..=62 {
                                let Some(s)=now.checked_sub(u64::from(a)) else {break};
                                let b=&self.ring[s as usize & 63];
                                earlier+=b.pending.count_ones();
                                // Even if every remaining rank turns up later.
                                // The current gate already includes all arrivals.
                                if until>0 && a<62 {earlier+=PEAK as u32-b.seen.count_ones();}
                                if earlier>=room {break}
                            }
                            if earlier>=room {break}
                        }
                        age=d;
                        selected=true;
                        break;
                    }
                }
            }
            let stamp = now-u64::from(age);
            let bucket = &mut self.ring[stamp as usize & 63];
            let preferred = priority(stamp);
            while bucket.pending!=0 {
                let high = bucket.pending & preferred;
                if selected && high==0 {break}
                let rank = (if high!=0 {high} else {bucket.pending}).trailing_zeros() as usize;
                let amount = &mut bucket.left[rank];
                let space = grant-result.sent;
                if space==0 || (*amount>space && self.policy==Policy::Whole) {
                    return result;
                }
                let take = space.min(*amount);
                *amount -= take;
                result.sent += take;
                emit(stamp,rank as u8,take,*amount==0);
                if *amount!=0 {return result}
                bucket.pending &= !(1u32<<rank);
                result.finished += 1;
                if age<first {break} // Recheck the certificate for every overtake.
            }
            if bucket.pending==0 {self.ages &= !(1u64<<age);}
        }
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn job(nominal:u64,rank:u8,bytes:u16) -> Arrival {Arrival{nominal,rank,bytes}}
    #[test]
    fn bounded_no_duplicate_or_overdraft() {
        let mut queue = Port::new(Policy::Whole);
        assert!(std::mem::size_of::<Port>()<=4096);
        let r = queue.step(10,[job(0,1,9),job(0,0,6),job(0,2,3),job(0,0,6),
                               job(1,0,1),job(0,20,1),job(0,3,0),job(0,3,1501)],
                           |t,x,n,f|assert_eq!((t,x,n,f),(0,0,6,true)));
        assert_eq!((r.rejected,r.sent,r.finished),(5,6,1));
        let r=queue.step(12,[job(0,0,6)],|_,_,_,_|{});
        assert_eq!((r.rejected,r.sent,r.finished),(1,12,2));
    }

    #[test]
    fn release_reordering_and_inclusive_last_gate() {
        let mut queue = Port::new(Policy::Whole);
        let mut log=Vec::new();
        for t in 0..200u64 {
            let v=[job(0,1,4),job(0,0,4),job(61,0,1)];
            let r=queue.step(if t==62 {5} else {0},v.into_iter().take(if t==62 {3} else {0}),
                            |i,x,n,_|log.push((i,x,n)));
            if t==63 {assert_eq!((r.expired,r.expired_bytes),(1,4))}
            if t==124 {assert_eq!((r.expired,r.expired_bytes),(1,1))}
        }
        assert_eq!(log,[(0,0,4)]);
        assert_eq!(queue.step(10,[job(137,0,3)],|_,_,_,_|{}).rejected,1);
        assert!(queue.same_state(&Port::new(Policy::Whole)));
    }

    #[test]
    fn no_early_service_or_stale_alias_after_wrap() {
        let mut queue = Port::new(Policy::Whole);
        for t in 0..300 {
            let r=queue.step(1,[job(t,0,1)],|stamp,rank,_,_|assert_eq!((stamp,rank),(t,0)));
            assert_eq!((r.sent,r.rejected,r.expired),(1,0,0));
        }
    }

    #[test]
    fn fluid_can_split_at_a_tick_boundary() {
        for policy in [Policy::Fluid,Policy::Whole] {
            let mut queue=Port::new(policy);
            let a=queue.step(3,[job(0,0,5)],|_,_,_,f|assert!(!f));
            let b=queue.step(2,[],|_,_,_,f|assert!(f));
            match policy {
                Policy::Fluid => assert_eq!((a.sent,b.sent,b.finished),(3,2,1)),
                Policy::Whole => assert_eq!((a.sent,b.sent,b.finished),(0,0,0)),
            }
        }
    }
    #[test]
    fn move_only_live_work() {
        let mut a=Port::new(Policy::Whole);
        let mut b=Port::new(Policy::Whole);
        for t in 0..63 {
            let jobs=if t==0 || t==1 {vec![job(t,0,1),job(t,1,2)]} else {vec![]};
            a.step(0,jobs,|_,_,_,_|unreachable!());
            b.step(0,[],|_,_,_,_|unreachable!());
        }
        a.promote(&mut b,|_,r|r==1);
        let mut log=vec![];
        let x=a.step(5,[job(1,1,1)],|n,r,p,_|log.push((n,r,p)));
        let y=b.step(5,[],|n,r,p,_|log.push((n,r,p)));
        assert_eq!((x.expired,x.rejected,x.sent,y.sent),(2,1,1,2));
        assert_eq!(log,[(1,0,1),(1,1,2)]);
    }

    #[test]
    fn one_spare_place_is_necessary_for_the_certificate() {
        for (now,capacity,chosen) in [(62,1,0),(62,2,1),(61,1,0),(61,2,1)] {
            let mut q=Port::new(Policy::Whole);
            let mut slots=[0u16;64];
            slots[now]=capacity;
            for _ in 0..now {q.step(0,[],|_,_,_,_|{});}
            let mut log=vec![];
            q.step_ranked(capacity,[job(0,0,1),job(1,0,1)],|t|u32::from(t==1),
                Some((1,&slots)),|stamp,_,_,_|log.push(stamp));
            // At 61 the 19 not-yet-seen ranks could still be admitted.
            assert_eq!(log[0],if now==61 {0} else {chosen});
        }
    }

    #[test]
    fn same_deadline_and_unchanged_throughput_under_reordering() {
        let mut seed=919u32;
        let mut rnd=|| {
            seed=seed.wrapping_mul(1664525).wrapping_add(1013904223);
            seed>>10
        };
        let slots:Vec<u16>=(0..121).map(|t|if t%6==0 {0} else {1+(rnd()%23) as u16}).collect();
        let mut input=vec![vec![];4128];
        for t in 0..4000 {
            for r in 0..20 {
                if rnd()%5==0 {continue}
                let lag=(rnd()%63) as usize;
                input[t+lag].push(job(t as u64,r,1));
            }
        }
        let mut results=vec![];
        for policy in 0..3 {
            let mut q=Port::new(Policy::Whole);
            let mut delivered=0;
            for (t,batch) in input.iter().enumerate() {
                let grant=slots[t%slots.len()];
                let step=q.step_ranked(grant,batch.iter().copied(),
                    |s|if policy==0 {0} else {0x1ff ^ ((s as u32)&255)},
                    (policy==2).then_some((1,&slots)),|_,_,_,_|{});
                assert_eq!(step.rejected,0);
                delivered+=usize::from(step.finished);
            }
            results.push(delivered);
        }
        assert_eq!(results,vec![results[0];3]);
    }

}
