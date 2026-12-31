//! Periodic coupling of gate lags with measured period charges. Only UDP trials use sockets.
mod causal_port;
mod dispatch_clock;
mod fair_port;
#[allow(dead_code)]
mod frame_udp;
use causal_port::{Arrival,Policy,Port};
use std::{env,fs,path::Path,thread};
use std::sync::atomic::{AtomicUsize,Ordering};

const K:usize = 1250;
const HZ:usize = 90;
const TICKS:usize = 100*HZ;
const CYCLES:usize = 720; // lcm(90,144)
const S:usize = 100*CYCLES;
const JOBS:usize = K*CYCLES;
const FEE:usize = 596;

struct Model {
    phase: Vec<u16>,
    slots: [Vec<u16>;2],
    fees: Vec<u16>,
}

impl Model {
    fn load(root:&Path)->Self {
        let text=fs::read_to_string(root.join("port.txt")).unwrap();
        let mut rows=text.lines().map(|line|line.split_whitespace()
             .map(|s|s.parse::<u16>().unwrap()).collect::<Vec<_>>());
        let phase=rows.next().unwrap();
        assert_eq!(phase.len(),K);
        assert!(phase.is_sorted() && phase[K-1]<100);
        let slots=[rows.next().unwrap(),rows.next().unwrap()];
        for v in &slots {
            assert_eq!(v.len(),TICKS);
            let mut ordinal=0;
            for (i,&count) in v.iter().enumerate() {
                assert!(count<=23);
                for _ in 0..count {
                    let release=ordinal/K*100+phase[ordinal%K] as usize;
                    assert!(release<=i && i<release+63);
                    ordinal+=1;
                }
            }
            assert_eq!(ordinal,HZ*K);
        }
        let fees=rows.inspect(|row|assert_eq!(row.len(),144)).flatten().collect::<Vec<_>>();
        assert_eq!(fees.len(),144*8);
        assert!(fees.iter().all(|&x|x>0 && x<=1500));
        Self{phase,slots,fees}
    }
    fn charges(&self,side:u8,stride:i32)->Vec<u16> {
        let mut out=vec![FEE as u16;K*144];
        // -5 constant, -4..-1 synchronous copies of one trial, 0 mixed, >0 rotations.
        if stride != -5 {
            for g in 0..K {
                let trial=if stride<0 {(-stride-1) as usize} else {g%4};
                let offset=stride.max(0) as usize*(g/4);
                let start=(2*trial+side as usize)*144;
                for j in 0..144 {out[j*K+g]=self.fees[start+(offset+j)%144];}
            }
        }
        out
    }
}

#[derive(Copy,Clone)]
struct Ready {rank:u8,lag:u8,group:u16}
struct Gates {
    at: Vec<Vec<Ready>>,
    first: [usize;100],
    late: usize,
    lost: usize,
}

impl Gates {
    fn load(model:&Model,delays:&[u8])->Self {
        assert_eq!(delays.len(),K*HZ);
        let mut counts=[0usize;100];
        let mut first=[K;100];
        for (g,&p) in model.phase.iter().enumerate() {
            let t=p as usize;
            first[t]=first[t].min(g);
            counts[t]+=1;
            assert!(counts[t]<=20);
        }
        let mut at=vec![Vec::new();TICKS];
        let (mut late,mut lost)=(0,0);
        for (id,&lag) in delays.iter().enumerate() {
            let g=id%K;
            let phase=model.phase[g] as usize;
            let rank=(g-first[phase]) as u8;
            let t=(id/K*100+phase+lag as usize)%TICKS;
            match lag {
                0..=62 => at[t].push(Ready{rank,lag,group:g as u16}),
                63 => late+=1,
                64 => lost+=1,
                _ => panic!("lag"),
            }
        }
        Self{at,first,late:late*8,lost:lost*8}
    }
}

// Record the steady state only. Prior-period arrivals are supplied through the
// gate list. Equality of the two complete queue states proves cycle closure.
fn replay(gates:&Gates,slots:&[u16],fees:&[u16],policy:Policy,delays:&mut [u8])->(usize,usize) {
    let mut port=Port::new(policy);
    for pass in 0..5 {
        let old=port.clone();
        let (mut sent,mut completed)=(0,0);
        if pass!=0 {delays.fill(0)}
        for t in 0..S {
            let now=port.tick();
            let local=t%TICKS;
            let grant=slots[local]*FEE as u16;
            let incoming=gates.at[local].iter().filter_map(|r|{
                let nominal=now.checked_sub(r.lag as u64)?;
                let bytes=fees[(nominal as usize/100%144)*K+r.group as usize];
                Some(Arrival{nominal,rank:r.rank,bytes})
            });
            let step=port.step(grant,incoming,|stamp,rank,_,done|{
                if done && pass!=0 && !delays.is_empty() {
                    let g=gates.first[stamp as usize%100]+rank as usize;
                    let j=g*CYCLES+(stamp as usize/100)%CYCLES;
                    debug_assert_eq!(delays[j],0);
                    delays[j]=10+(now-stamp) as u8; // age at end of service tick, in ninths of a ms
                }
            });
            assert_eq!(step.rejected,0);
            sent+=step.sent as usize;
            completed+=step.finished as usize;
        }
        if pass!=0 && old.same_state(&port) {return (sent,completed)}
    }
    panic!("period did not close: cannot infer a steady cycle");
}

#[derive(Debug,Default,PartialEq,Eq)]
struct Stats {
    completed:usize, worst:usize, longest:usize, empty:usize,
    stale:usize, worst_stale:usize, max_gap:usize, peak_age:usize,
}

fn summarize(delays:&[u8])->Stats {
    let mut s=Stats{worst:CYCLES,..Default::default()};
    for track in delays.chunks_exact(CYCLES) {
        let mut count=0;
        let mut overdue=0;
        let Some(last)=track.iter().rposition(|&d|d!=0) else {
            s.empty+=1;
            s.worst=0;
            s.longest=CYCLES;
            s.stale+=S;
            s.worst_stale=S;
            continue;
        };
        let mut prev=last;
        let mut previous_age=track[last] as usize;
        for (i,&age) in track.iter().enumerate() {
            if age==0 {continue}
            count+=1;
            let distance=if i>prev {i-prev} else {i+CYCLES-prev};
            s.longest=s.longest.max(distance-1);
            let current=distance*100+age as usize;
            s.max_gap=s.max_gap.max(current-previous_age);
            s.peak_age=s.peak_age.max(current);
            // The previous generation becomes stale 270 ticks after sampling.
            overdue+=current.saturating_sub(270);
            previous_age=age as usize;
            prev=i;
        }
        s.worst=s.worst.min(count);
        s.completed+=count;
        s.stale+=overdue;
        s.worst_stale=s.worst_stale.max(overdue);
    }
    s
}

fn run(m:&Model,gates:&Gates,plan:usize,side:u8,stride:i32)->String {
    let fees=m.charges(side,stride);
    let slots=&m.slots[plan-2];
    let demand=fees.iter().map(|&x|x as usize).sum::<usize>()*5;
    let mut delays=vec![0;JOBS];
    let (sent,completed)=replay(gates,slots,&fees,Policy::Whole,&mut delays);
    let stats=summarize(&delays);
    assert_eq!(stats.completed,completed);
    let (fluid,_)=replay(gates,slots,&fees,Policy::Fluid,&mut []);
    assert!(sent<=fluid && fluid<=demand && sent<=JOBS*FEE);
    let dropped=JOBS-completed-gates.late-gates.lost;
    format!("{plan},{side},{stride},{demand},{},{},{},{},{dropped},{completed},{},{},{},{},{},{}",
        demand-fluid,demand-sent,gates.lost,gates.late,stats.worst,stats.longest,
        stats.empty,stats.stale,stats.worst_stale,stats.max_gap)
}

fn main() {
    let mut args:Vec<_>=env::args_os().collect();
    if args.len()==6 && (args[1]=="--ingress-udp" || args[1]=="--ingress-access-udp"
        || args[1]=="--ingress-prune-udp" || args[1]=="--ingress-prune-access-udp") {
        return dispatch_clock::calendar_udp::serial_udp::nested_udp::progress_udp::run(
            Path::new(&args[2]),Path::new(&args[3]),Path::new(&args[4]),
            args[1]=="--ingress-access-udp" || args[1]=="--ingress-prune-access-udp",
            args[1]=="--ingress-prune-udp" || args[1]=="--ingress-prune-access-udp",Some(Path::new(&args[5])));
    }
    if args.len()==5 && (args[1]=="--progress-udp" || args[1]=="--progress-access-udp"
        || args[1]=="--prune-udp" || args[1]=="--prune-access-udp") {
        return dispatch_clock::calendar_udp::serial_udp::nested_udp::progress_udp::run(
            Path::new(&args[2]),Path::new(&args[3]),Path::new(&args[4]),
            args[1]=="--progress-access-udp" || args[1]=="--prune-access-udp",
            args[1]=="--prune-udp" || args[1]=="--prune-access-udp",None);
    }
    if args.len()==6 && (args[1]=="--fair-udp" || args[1]=="--access-udp") {
        return dispatch_clock::calendar_udp::serial_udp::nested_udp::fair_udp::run(
            Path::new(&args[2]),Path::new(&args[3]),[Path::new(&args[4]),Path::new(&args[5])],args[1]=="--access-udp");
    }
    if args.len()==5 && (args[1]=="--nested-udp" || args[1]=="--guard-udp") {
        return dispatch_clock::calendar_udp::serial_udp::nested_udp::run(
            Path::new(&args[2]),Path::new(&args[3]),Path::new(&args[4]),args[1]=="--guard-udp");
    }
    if args.len()==5 && (args[1]=="--tail-udp" || args[1]=="--grace-udp" || args[1]=="--loss-udp") {
        return dispatch_clock::calendar_udp::serial_udp::tail(
            Path::new(&args[2]),Path::new(&args[3]),Path::new(&args[4]),args[1].to_str().unwrap());
    }
    if args.len()==4 && args[1]=="--expiry-udp" {
        return dispatch_clock::calendar_udp::serial_udp::expiry(Path::new(&args[2]),Path::new(&args[3]));
    }
    if args.len()==5 && args[1]=="--serial-udp" {
        return dispatch_clock::calendar_udp::serial_udp::run(
            Path::new(&args[2]),Path::new(&args[3]),Path::new(&args[4]));
    }
    if args.len()==4 && args[1]=="--calendar-udp" {
        return dispatch_clock::calendar_udp::run(Path::new(&args[2]),Path::new(&args[3]));
    }
    if args.len()==3 {
        if let Some(mode)=args[1].to_str().filter(|v|matches!(*v,"--clock"|"--udp"|"--udp-both")){
            return dispatch_clock::run(Path::new(&args[2]),mode);
        }
    }
    let guard=if args.len()>=4 && args[args.len()-2]=="--guard" {
        let target=args.pop().unwrap().to_str().unwrap().parse::<usize>().unwrap();
        assert!(target<=60,"guard offset must be 0..60");
        args.pop();
        Some(target)
    } else {None};
    let equal=args.len()>=3 && args.last().unwrap()=="--equal";
    let tied=equal || (args.len()>=3 && args.last().unwrap()=="--ties");
    let fair=tied || guard.is_some() || (args.len()>=3 && args.last().unwrap()=="--fair");
    if fair && guard.is_none() {args.pop();}
    assert!(args.len()==2 || args.len()==3,"joint_port INPUT_DIRECTORY [WORKERS] [--fair | --guard OFFSET | --ties | --equal]");
    let root=Path::new(&args[1]);
    let workers=args.get(2).map(|v|v.to_str().unwrap().parse::<usize>().unwrap()).unwrap_or(2);
    assert!((1..=8).contains(&workers));
    let model=Model::load(root);
    let mut conditions:Vec<(Vec<String>,Vec<u8>)>=Vec::new();
    for fast in 0..2 {
        for trial in 0..4 {
            let path=root.join(format!("lag-{fast}-{trial}.bin"));
            if !path.exists(){continue}
            let data=fs::read(path).unwrap();
            let name=format!("{fast},{trial}");
            if let Some(r)=conditions.iter_mut().find(|r|r.1==data) {r.0.push(name)}
            else {conditions.push((vec![name],data))}
        }
    }
    assert!(!conditions.is_empty(),"no input");
    let mut cases=vec![];
    for plan in [2,3] {
        cases.push((plan,0,-5));
        for side in 0..2 {
            for stride in -4..144 {
                if stride<=0 || (stride%2!=0 && stride%3!=0) {cases.push((plan,side,stride));}
            }
        }
    }
    if tied {cases.retain(|&(_,_,stride)|stride== -5);}
    else if fair {cases.retain(|&(_,_,stride)|stride<=0);}
    let mut results=Vec::new();
    for (names,data) in conditions {
        let gates=Gates::load(&model,&data);
        let next=AtomicUsize::new(0);
        let mut records=thread::scope(|scope|{
            let mut handles=Vec::new();
            for _ in 0..workers {
                handles.push(scope.spawn(||{
                    let mut rows=vec![];
                    loop {
                        let i=next.fetch_add(1,Ordering::Relaxed);
                        if i>=cases.len(){break}
                        let (plan,side,stride)=cases[i];
                        let row=if fair {fair_port::compare(&model,&gates,plan,side,stride,guard,tied.then_some(equal))}
                            else {run(&model,&gates,plan,side,stride)};
                        rows.push((i,row));
                    }
                    rows
                }));
            }
            handles.into_iter().flat_map(|t|t.join().unwrap()).collect::<Vec<_>>()
        });
        records.sort_by_key(|x|x.0);
        for name in names {
            for (i,row) in &records {results.push((name.clone(),*i,row.clone()));}
        }
    }
    results.sort_unstable();
    if fair {println!("{}",fair_port::HEADER);}
    else {println!("fast,trial,plan,side,stride,charged,fluid_short,whole_short,lost,late,queue_drop,done,worst,streak,empty,stale,worst_stale,max_gap");}
    for (name,_,row) in results {println!("{name},{row}");}
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn seam_accounting() {
        let mut times=[0u8;CYCLES];
        times[1]=10;
        times[CYCLES-2]=72;
        let s=summarize(&times);
        assert_eq!(s.longest,CYCLES-4);
        assert_eq!(s.max_gap,(CYCLES-3)*100+62);
        assert_eq!(s.stale,S-540+82);
        let mut v=vec![10;CYCLES];
        v.extend([0;CYCLES]);
        let s=summarize(&v);
        assert_eq!((s.worst,s.empty,s.stale,s.longest),(0,1,S,CYCLES));
    }
}
