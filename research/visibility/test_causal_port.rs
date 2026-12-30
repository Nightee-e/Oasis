//! Differential test with an ordered map, independent of the ring and its age masks.
mod causal_port;

#[cfg(test)]
mod oracle {
    use super::causal_port::{Arrival,Policy,Port};
    use std::collections::BTreeMap;

    #[test]
    fn compare_full_event_log() {
        for policy in [Policy::Whole,Policy::Fluid] {
            let mut list = BTreeMap::<(u64,u8),u16>::new();
            let mut q = Port::new(policy);
            let mut seed = 103u32;
            let mut next = || {
                seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                seed >> 7
            };
            for t in 0..4000u64 {
                assert_eq!(q.tick(),t);
                let mut expired = (0,0);
                list.retain(|&(when,_),amount| {
                    if t-when<63 {return true}
                    expired.0+=u32::from(*amount!=0);
                    expired.1+=u32::from(*amount);
                    false
                });
                let mut reject = 0;
                let mut batch = vec![];
                for _ in 0..(next()%30) {
                    let nominal = (t+1).saturating_sub(u64::from(next()%70));
                    let rank = (next()%21) as u8;
                    let bytes = (next()%1510) as u16;
                    batch.push(Arrival{nominal,rank,bytes});
                    if nominal>t || t-nominal>=63 || rank>=20 || !(1..=1500).contains(&bytes)
                        || list.contains_key(&(nominal,rank)) {reject+=1;continue}
                    list.insert((nominal,rank),bytes);
                }
                let grant = if t%700<100 {0} else {(next()%21000) as u16};
                let mut left = grant;
                let mut expected = vec![];
                for (&(stamp,rank),n) in &mut list {
                    if *n==0 {continue}
                    if left==0 || (policy==Policy::Whole && *n>left) {break}
                    let part = left.min(*n);
                    *n-=part;
                    left-=part;
                    expected.push((stamp,rank,part,*n==0));
                }
                let mut actual = vec![];
                let stats = q.step(grant,batch,|s,r,b,f|actual.push((s,r,b,f)));
                assert_eq!(actual,expected);
                assert_eq!(stats.rejected,reject);
                assert_eq!((stats.expired,stats.expired_bytes),expired);
                assert_eq!(stats.sent,grant-left);
                assert_eq!(stats.finished as usize,actual.iter().filter(|x|x.3).count());
            }
        }
    }
}
