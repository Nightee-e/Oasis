//! Give priority to an update whose preceding sample did not complete.
//! This is a local, causal policy for skippable state only.
use super::{Arrival,CYCLES,FEE,Gates,JOBS,K,Model,Policy,Port,S,Stats,TICKS,replay,summarize};

pub const HEADER:&str="fast,trial,plan,side,stride,lost,late,ready,ready_min,ready_run,ready_empty,ready_stale,ready_tail,ready_peak,base,base_min,base_run,base_empty,base_stale,base_tail,base_peak,base_gap,repair,repair_min,repair_run,repair_empty,repair_stale,repair_tail,repair_peak,repair_gap,gained,lost_after,more,less,rounds";

#[derive(Clone)]
pub(super) struct Repair {
    urgent: Port,
    normal: Port,
    // Two generations of completion bits by nominal tick and rank. A generation
    // finishes by +62, before the group's next generation begins at +100.
    ok: [u32;200],
    hold: usize,
}

impl Repair {
    pub(super) fn new()->Self {
        Self{urgent:Port::new(Policy::Whole),normal:Port::new(Policy::Whole),ok:[0;200],hold:0}
    }
    pub(super) fn same_state(&self,prev:&Self)->bool {
        self.hold==prev.hold && self.ok==prev.ok && self.urgent.same_state(&prev.urgent) &&
            self.normal.same_state(&prev.normal)
    }
    pub(super) fn step(&mut self,grant:u16,guard:Option<(&[u16],usize)>,incoming:impl Iterator<Item=Arrival>,scratch:&mut [Vec<Arrival>;2],
            mut complete:impl FnMut(u64,u8)) {
        let now=self.urgent.tick();
        assert_eq!(now,self.normal.tick());
        self.ok[now as usize%200]=0;
        for v in &mut *scratch {v.clear()}
        for a in incoming {
            // Trusted, unique gate records only. No predictions about the next tick.
            assert!(a.nominal<=now && now-a.nominal<63 && a.rank<20);
            let prev=(a.nominal as usize%200+100)%200;
            let normal=(self.ok[prev] & (1<<a.rank))!=0;
            scratch[usize::from(normal)].push(a);
        }
        if self.hold!=0 {self.hold-=1}
        else if let Some((slots,limit))=guard.filter(|_| !scratch[0].is_empty()) {
            // Simulate only this tick’s known work. Test admission as ordinary
            // packets, leaving all future arrivals out. No future fees are read.
            assert_eq!(grant,slots[now as usize%TICKS]*FEE as u16);
            let mut probe=self.clone();
            let mut pending=[0u32;63];
            for a in &scratch[0] {pending[(now-a.nominal) as usize]|=1<<a.rank}
            let mut count=scratch[0].len();
            for d in 0..=limit {
                let grant=slots[(now as usize+d)%TICKS]*FEE as u16;
                let urgent=probe.urgent.step(grant,[],|_,_,_,_|{});
                let batch=if d==0 {&scratch[..]} else {&scratch[..0]};
                probe.normal.step(grant-urgent.sent,batch.iter().flatten().copied(),|t,r,_,_|{
                    let mask=&mut pending[(now-t) as usize];
                    if (now-t) as usize+d<=limit && (*mask & (1<<r))!=0 {
                        *mask &= !(1<<r);
                        count-=1;
                    }
                });
                if count==0 {break}
            }
            if count>0 {
                // Include older at-risk packets, which could otherwise be overtaken.
                // Apply priority on this gate and the following 100 gates.
                self.hold=100;
                self.normal.promote(&mut self.urgent, |stamp,r|{
                    self.ok[(stamp as usize%200+100)%200] & (1<<r)==0
                });
            }
            else {let [urgent,normal]=scratch;normal.append(urgent);}
        }
        let mut left=grant;
        for (port,list) in [&mut self.urgent,&mut self.normal].into_iter().zip(scratch) {
            let result=port.step(left,list.iter().copied(),|nominal,rank,_,done|{
                assert!(done);
                self.ok[nominal as usize%200]|=1<<rank;
                complete(nominal,rank);
            });
            assert_eq!(result.rejected,0);
            left-=result.sent;
        }
    }
}

// Equal prices only. Earlier deadlines win except for a certified exchange.
// Within one deadline, give precedence to groups that missed a generation.
fn ties(gates:&Gates,slots:&[u16],delays:&mut [u8],advance:bool)->usize {
    let mut q=Port::new(Policy::Whole);
    let mut ok=[0u32;200];
    let mut high=[0u32;64];
    for pass in 0..8 {
        let before=q.clone();
        let old=ok;
        delays.fill(0);
        for t in 0..S {
            let now=q.tick();
            let tick=now as usize;
            ok[tick%200]=0;
            high[tick%64]=!ok[(tick+100)%200];
            let incoming=gates.at[t%TICKS].iter().filter_map(|r|{
                Some(Arrival{nominal:now.checked_sub(r.lag as u64)?,rank:r.rank,bytes:FEE as u16})
            });
            let result=q.step_ranked(slots[t%TICKS]*FEE as u16,incoming,
                |nominal|high[nominal as usize%64],advance.then_some((FEE as u16,slots)),|stamp,rank,_,done|{
                    assert!(done);
                    ok[stamp as usize%200]|=1<<rank;
                    let g=gates.first[stamp as usize%100]+rank as usize;
                    let j=g*CYCLES+(stamp as usize/100)%CYCLES;
                    assert_eq!(delays[j],0);
                    delays[j]=10+(now-stamp) as u8;
                });
            assert_eq!(result.rejected,0);
        }
        // For live stamps t-1 through t-63, high is fully determined by
        // ok[t-101 .. t-163], all still held in the two-generation history.
        if pass>0 && old==ok && q.same_state(&before) {return pass+1}
    }
    panic!("tie policy did not close");
}

fn schedule(gates:&Gates,slots:&[u16],fees:&[u16],delays:&mut [u8],guard:Option<usize>)->usize {
    let mut q=Repair::new();
    let mut scratch=[Vec::new(),Vec::new()];
    for pass in 0..8 {
        let before=q.clone();
        delays.fill(0);
        for t in 0..S {
            let now=q.normal.tick();
            let incoming=gates.at[t%TICKS].iter().filter_map(|r|{
                let nominal=now.checked_sub(r.lag as u64)?;
                let bytes=fees[(nominal as usize/100%144)*K+r.group as usize];
                Some(Arrival{nominal,rank:r.rank,bytes})
            });
            q.step(slots[t%TICKS]*FEE as u16,guard.map(|v|(slots,v)),incoming,&mut scratch,|stamp,rank|{
                let g=gates.first[stamp as usize%100]+rank as usize;
                let j=g*CYCLES+(stamp as usize/100)%CYCLES;
                assert_eq!(delays[j],0);
                delays[j]=10+(now-stamp) as u8;
            });
        }
        if pass>0 && q.same_state(&before) {return pass+1}
    }
    panic!("repair did not reach an eight-second cycle");
}

// Remove *all* service contention and send every timely input at the first
// eligible gate. No individual scheduling policy can make information younger.
fn earliest(gates:&Gates)->Vec<u8> {
    let mut best=vec![0;JOBS];
    for t in 0..S {
        for r in &gates.at[t%TICKS] {
            let j=(t+S-r.lag as usize)%S/100;
            let slot=&mut best[r.group as usize*CYCLES+j];
            assert_eq!(*slot,0);
            *slot=10+r.lag;
        }
    }
    best
}

fn stats(t:&Stats)->String {
    format!("{},{},{},{},{},{},{}",t.completed,t.worst,t.longest,t.empty,
            t.stale,t.worst_stale,t.peak_age)
}

pub(super) fn compare(m:&Model,gates:&Gates,plan:usize,side:u8,stride:i32,guard:Option<usize>,tied:Option<bool>)->String {
    let fees=m.charges(side,stride);
    let slots=&m.slots[plan-2];
    let ready=earliest(gates);
    let bound=summarize(&ready);
    assert_eq!(bound.completed+gates.late+gates.lost,JOBS);
    let mut base=vec![0;JOBS];
    replay(gates,slots,&fees,Policy::Whole,&mut base);
    let mut repair=vec![0;JOBS];
    let rounds=if let Some(advance)=tied {
        assert_eq!(stride,-5);
        ties(gates,slots,&mut repair,advance)
    } else {schedule(gates,slots,&fees,&mut repair,guard)};
    let a=summarize(&base);
    let b=summarize(&repair);
    if tied.is_some() {assert_eq!(a.completed,b.completed);}
    for s in [&a,&b] {
        assert!(s.worst<=bound.worst && s.longest>=bound.longest);
        assert!(s.stale>=bound.stale && s.worst_stale>=bound.worst_stale);
        assert!(s.empty!=0 || s.peak_age>=bound.peak_age);
    }
    let (mut gained,mut lost,mut more,mut less)=(0,0,0,0);
    for g in 0..K {
        let mut diff=0;
        for j in g*CYCLES..(g+1)*CYCLES {
            for age in [base[j],repair[j]] {
                assert!(age==0 || (ready[j]!=0 && ready[j]<=age && age<=72));
            }
            if base[j]==0 && repair[j]!=0 {gained+=1;diff+=1}
            if base[j]!=0 && repair[j]==0 {lost+=1;diff-=1}
        }
        if diff>0 {more+=1}
        if diff<0 {less+=1}
    }
    assert_eq!(a.completed+gained,b.completed+lost);
    format!("{plan},{side},{stride},{},{},{},{},{},{},{},{gained},{lost},{more},{less},{rounds}",
            gates.lost,gates.late,stats(&bound),stats(&a),a.max_gap,stats(&b),b.max_gap)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn item(t:u64, rank:u8)->Arrival {Arrival{nominal:t,rank,bytes:596}}
    #[test]
    fn prefer_missed_then_return_to_normal() {
        let mut p=Repair::new();
        let mut scratch=[vec![],vec![]];
        let mut log=vec![];
        for t in 0..=201 {
            let batch=if t%100==0 {vec![item(t,0),item(t,1)]} else {vec![]};
            let limit=if t%100==0 || t==101 {596} else {0};
            p.step(limit,None,batch.into_iter(),&mut scratch,|nom,rank|log.push((t,nom,rank)));
        }
        assert_eq!(log,[(0,0,0),(100,100,1),(101,100,0),(200,200,0)]);
        assert!(std::mem::size_of::<Repair>()<=8192);
    }

    #[test]
    fn missing_arrival_priority_survives_wrap() {
        let mut p=Repair::new();
        let mut scratch=[vec![],vec![]];
        let mut log=vec![];
        for t in 0..=463 {
            let batch=match t {
                300=>vec![item(300,0)],
                462=>vec![item(400,0),item(400,1)],
                _=>vec![],
            };
            p.step(596,None,batch.into_iter(),&mut scratch,|n,r|log.push((t,n,r)));
        }
        assert_eq!(log,[(300,300,0),(462,400,1)]);
    }

    #[test]
    fn ingress_alone_can_force_a_gap() {
        let mut gate=Gates{at:vec![vec![];TICKS],first:[0;100],late:0,lost:0};
        // One timely receipt from the end of each second crosses the boundary.
        gate.at[2].push(super::super::Ready{group:0,rank:0,lag:3});
        let times=earliest(&gate);
        assert_eq!(times[89],13);
        let s=summarize(&times[..CYCLES]);
        assert_eq!((s.completed,s.longest,s.peak_age,s.max_gap),(8,89,9013,9000));
        assert_eq!(s.stale,8*(9013-270));
    }
    #[test]
    fn forecast_uses_inclusive_limit_and_only_current_work() {
        // Rank zero got its preceding sample. At t=100 both arrive and only
        // one fits now. Invisible later arrivals cannot affect this decision.
        for extra in [160,161] {
            let mut p=Repair::new();
            let mut scratch=[vec![],vec![]];
            let mut log=vec![];
            let mut slots=vec![0;TICKS];
            for t in [0,100,extra] {slots[t]=1;}
            for t in 0..=201 {
                let batch=match t {
                    0=>vec![item(0,0)],
                    100=>vec![item(100,0),item(100,1)],
                    _=>vec![],
                };
                p.step(slots[t]*596,Some((&slots,60)),batch.into_iter(),&mut scratch,
                       |n,r|log.push((t,n,r)));
                if t==100 {assert_eq!(p.hold,if extra==160 {0} else {100});}
            }
            let first=u8::from(extra>160);
            assert_eq!(log,[(0,0,0),(100,100,first),(extra,100,1-first)]);
            assert_eq!(p.hold,0);
        }
    }

    #[test]
    fn new_risk_must_not_overtake_older_at_risk_work() {
        let mut p=Repair::new();
        let mut scratch=[vec![],vec![]];
        let mut slots=vec![0;TICKS];
        slots[1]=1;
        let mut log=vec![];
        for t in 0..64 {
            let batch=if t<=1 {vec![item(t as u64,0)]} else {vec![]};
            p.step(slots[t]*596,Some((&slots,60)),batch.into_iter(),&mut scratch,
                   |n,r|log.push((t,n,r)));
            if t==0 {assert_eq!(p.hold,0);}
            if t==1 {assert_eq!(p.hold,100);}
        }
        assert_eq!(log,[(1,0,0)]);
    }

}
