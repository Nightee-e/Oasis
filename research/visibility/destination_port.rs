//! Periodic unit-price scheduling across several destinations.
//! Four replicated send classes, independent ingress/egress, no global graph.
use std::cmp::Reverse;
use std::collections::BinaryHeap;
use std::{env,fs,path::Path};

const K:usize=1250;
const PERIOD:usize=9000;
const N:usize=90*K;
const CLASSES:usize=4;

#[derive(Clone,Copy,PartialEq,Eq,PartialOrd,Ord,Debug)]
struct Packet {stamp:usize,group:usize,source:usize}
impl Packet {
    fn dest(self,reverse:bool)->usize {
        (self.source+if reverse {K*4-self.group} else {self.group})%CLASSES
    }
    fn id(self)->usize {
        self.source*N+self.group*90+self.stamp/100%90
    }
}

#[derive(Clone,Copy,Debug)]
enum Mode {Quota(usize),Receive,Oldest,Fill,Capped(usize)}

type Queue=BinaryHeap<Reverse<Packet>>;
fn first(q:&mut Queue,t:usize)->Option<Packet> {
    while let Some(&Reverse(job))=q.peek() {
        if job.stamp+63>t {return Some(job)}
        q.pop();
    }
    None
}

fn snapshot(q:&mut [Queue],t:usize)->Vec<(usize,usize,usize,usize)> {
    let mut result=vec![];
    for (i,list) in q.iter_mut().enumerate() {
        first(list,t);
        for &Reverse(p) in list.iter() {
            result.push((i,t-p.stamp,p.group,p.source));
        }
    }
    result.sort_unstable();
    result
}

fn permutations()->Vec<[usize;4]> {
    let mut out=vec![];
    for code in 0..256 {
        let row=std::array::from_fn(|i|(code>>(2*i)) & 3);
        if (0..4).all(|j|row.contains(&j)) {out.push(row)}
    }
    assert_eq!(out.len(),24);
    out
}

// One subslot. Each non-empty queue offers its oldest job. Every partial
// matching extends to a permutation using possibly idle output positions.
fn pick(offers:&mut [(Packet,usize)],perms:&[[usize;4]],mode:Mode,queues:&[Queue],t:usize)->u16 {
    offers.sort_unstable();
    if matches!(mode,Mode::Oldest) {
        let (mut rows,mut cols,mut chosen)=(0u16,0u16,0u16);
        for &(_,i) in offers.iter() {
            let (r,c)=(1<<(i/4),1<<(i%4));
            if rows&r==0 && cols&c==0 {
                rows|=r;
                cols|=c;
                chosen|=1<<i;
            }
        }
        return chosen
    }
    // At most 4*20=80 as the secondary objective. Distinct queue
    // ranks contribute distinct bits, so the tertiary score is below 65536.
    let balance=match mode {
        Mode::Capped(limit)=>offers.first().is_some_and(|x|t-x.0.stamp<limit),
        _=>false,
    };
    let mut score=[0u32;16];
    for (position,&(_,i)) in offers.iter().enumerate() {
        let weight=if balance {queues[i].len().min(20) as u32} else {0};
        score[i]=(1<<23)+(weight<<16)+(1<<(15-position));
    }
    let mut best=(0,0);
    for perm in perms {
        let (mut value,mut used)=(0,0);
        for (r,&c) in perm.iter().enumerate() {
            let i=4*r+c;
            if score[i]!=0 {used|=1<<i;value+=score[i]}
        }
        if value>best.0 {best=(value,used)}
    }
    best.1
}

#[derive(Debug,PartialEq,Eq)]
struct Totals {
    done:usize,worst:usize,run:usize,empty:usize,stale:usize,peak:usize,gap:usize,
}

fn totals(ages:&[u8])->Totals {
    let mut s=Totals{done:0,worst:90,run:0,empty:0,stale:0,peak:0,gap:0};
    for track in ages.chunks_exact(90) {
        let count=track.iter().filter(|&&x|x!=0).count();
        s.done+=count;
        s.worst=s.worst.min(count);
        let Some(mut prev)=track.iter().rposition(|&x|x!=0) else {
            s.run=90;
            s.empty+=1;
            s.stale+=PERIOD;
            continue;
        };
        for (i,&age) in track.iter().enumerate() {
            if age==0 {continue}
            let d=if i>prev {i-prev} else {90+i-prev};
            let peak=100*d+age as usize;
            s.peak=s.peak.max(peak);
            s.gap=s.gap.max(peak-track[prev] as usize);
            s.run=s.run.max(d-1);
            s.stale+=peak.saturating_sub(270);
            prev=i;
        }
    }
    s
}

struct Case {
    // (source, group, eligibility lag). Last second's arrivals can wrap.
    ready:Vec<Vec<(usize,usize,usize)>>,
    slots:Vec<usize>,
    perms:Vec<[usize;4]>,
}

impl Case {
    fn load(dir:&Path,extra:usize)->Self {
        let raw=fs::read_to_string(dir.join("port.txt")).unwrap();
        let mut lines=raw.lines().map(|l|l.split_whitespace().map(|v|v.parse::<usize>().unwrap()).collect::<Vec<_>>());
        let phase=lines.next().unwrap();
        let slots=lines.nth(1).unwrap();
        assert_eq!((phase.len(),slots.len()),(K,PERIOD));
        assert!(phase.is_sorted() && phase[K-1]<100);
        let mut ordinal=0;
        for (t,&capacity) in slots.iter().enumerate() {
            assert!(capacity<=22);
            for _ in 0..capacity {
                let r=ordinal/K*100+phase[ordinal%K];
                assert!(r<=t && t<r+63);
                ordinal+=1;
            }
        }
        assert_eq!(ordinal,N);
        let mut ready=vec![vec![];PERIOD];
        for source in 0..CLASSES {
            let bytes=fs::read(dir.join(format!("lag-1-{source}.bin"))).unwrap();
            assert_eq!(bytes.len(),N);
            for (id,b) in bytes.into_iter().enumerate() {
                let lag=b as usize+extra;
                assert!(lag<63,"this experiment requires all batches eligible");
                let g=id%K;
                ready[(id/K*100+phase[g]+lag)%PERIOD].push((source,g,lag));
            }
        }
        Self{ready,slots,perms:permutations()}
    }

    fn simulate(&self,mode:Mode,reverse:bool,output:Option<&Path>)->(Totals,usize) {
        let mut audit=vec![u16::MAX;if output.is_some(){N*4}else{0}];
        let size=match mode {Mode::Quota(d)=>4*d,Mode::Receive=>4,_=>16};
        let mut lists=vec![Queue::new();size];
        let mut ages=vec![0u8;N*4];
        let mut offers=Vec::with_capacity(16);
        for round in 0..6 {
            let before=snapshot(&mut lists,round*PERIOD);
            ages.fill(0);
            audit.fill(u16::MAX);
            let mut index=0;
            for step in 0..PERIOD {
                let t=round*PERIOD+step;
                for &(source,group,lag) in &self.ready[step] {
                    let Some(stamp)=t.checked_sub(lag) else {continue};
                    let p=Packet{stamp,group,source};
                    let i=match mode {
                        Mode::Quota(d)=>source*d+group%d,
                        Mode::Receive=>p.dest(reverse),
                        _=>4*source+p.dest(reverse),
                    };
                    lists[i].push(Reverse(p));
                }
                let mut emit=|job:Packet,pos:usize|{
                    if !audit.is_empty() {
                        let g=&mut audit[pos*4+job.source];
                        assert_eq!(*g,u16::MAX);
                        *g=job.group as u16;
                    }
                    assert!(job.stamp<=t && t-job.stamp<63);
                    let a=&mut ages[job.id()];
                    assert_eq!(*a,0);
                    *a=10+(t-job.stamp) as u8;
                };
                for _ in 0..self.slots[step] {
                    match mode {
                        Mode::Quota(d)=>{
                            let route=index%K%d;
                            for src in 0..4 {
                                let q=&mut lists[src*d+route];
                                if let Some(job)=first(q,t) {
                                    assert_eq!((job.source,job.group%d),(src,route));
                                    emit(q.pop().unwrap().0,index);
                                }
                            }
                        }
                        Mode::Receive=>{
                            for (sink,q) in lists.iter_mut().enumerate() {
                                if let Some(job)=first(q,t) {
                                    assert_eq!(job.dest(reverse),sink);
                                    emit(q.pop().unwrap().0,index);
                                }
                            }
                        }
                        Mode::Oldest|Mode::Fill|Mode::Capped(_)=>{
                            offers.clear();
                            for (i,q) in lists.iter_mut().enumerate() {
                                if let Some(p)=first(q,t) {offers.push((p,i))}
                            }
                            let mut mask=pick(&mut offers,&self.perms,mode,&lists,t);
                            let (mut used_src,mut used_dst)=(0u16,0u16);
                            while mask!=0 {
                                let i=mask.trailing_zeros() as usize;
                                mask&=mask-1;
                                let p=lists[i].pop().unwrap().0;
                                let (src,dst)=(1<<p.source,1<<p.dest(reverse));
                                assert_eq!((used_src&src,used_dst&dst),(0,0));
                                used_src|=src;
                                used_dst|=dst;
                                emit(p,index);
                            }
                        }
                    }
                    index+=1;
                }
            }
            assert_eq!(index,N);
            if round>0 && before==snapshot(&mut lists,(round+1)*PERIOD) {
                if let Some(path)=output {
                    use std::io::Write;
                    let bytes=audit.iter().flat_map(|v|v.to_le_bytes()).collect::<Vec<_>>();
                    fs::File::create_new(path).unwrap().write_all(&bytes).unwrap();
                }
                return (totals(&ages),round+1)
            }
        }
        panic!("period did not close");
    }
}

fn main() {
    let mut args=env::args_os().skip(1);
    let input=args.next().expect("destination_port INPUT_DIRECTORY NEW_TRACE_DIRECTORY [0|1]");
    let output=args.next().expect("trace directory");
    let output=Path::new(&output);
    let extra=match args.next().as_deref().and_then(|x|x.to_str()) {
        None|Some("0")=>0,
        Some("1")=>1,
        _=>panic!("expected 0 or 1"),
    };
    assert!(args.next().is_none());
    let m=Case::load(Path::new(&input),extra);
    fs::create_dir(output).unwrap();
    println!("extra,direction,method,parameter,jobs,done,miss,worst,run,empty,stale,peak,gap,rounds");
    for reverse in [false,true] {
        let dir=if reverse {"minus"} else {"plus"};
        let show=|name:&str,d:usize,mode:Mode|{
            let path=output.join(if name=="capped" && d==13 {format!("{dir}-explore.bin")}
                                 else {format!("{dir}-{name}.bin")});
            let save=(name=="source" || name=="capped" && (d==12 || d==13)).then_some(path.as_path());
            let (s,rounds)=m.simulate(mode,reverse,save);
            println!("{extra},{dir},{name},{d},{},{},{},{},{},{},{},{},{},{rounds}",
                4*N,s.done,4*N-s.done,s.worst,s.run,s.empty,s.stale,s.peak,s.gap);
            s.done
        };
        let src=show("source",1,Mode::Quota(1));
        let dst=show("sink",0,Mode::Receive);
        let mut prev=src;
        for d in [2,4,8,16,32,100,500,1000,1250] {
            let sent=show("quota",d,Mode::Quota(d));
            assert!(sent<=src);
            if d<=32 {assert!(sent<=prev);prev=sent}
            if d%4==0 || d==1250 {assert!(sent<=dst)}
        }
        for (name,mode) in [("oldest",Mode::Oldest),("fill",Mode::Fill)] {
            assert!(show(name,0,mode)<=src.min(dst));
        }
        for threshold in [9,10,11,12,13,14,15,18,63] {
            assert!(show("capped",threshold,Mode::Capped(threshold))<=src.min(dst));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn all_four_by_four_supports() {
        // Select or discard the first edge, independently of permutation search.
        let mut dp=vec![0u16;1<<16];
        let perms=permutations();
        let queues=vec![Queue::new();16];
        for mask in 1usize..=65535 {
            let i=mask.trailing_zeros() as usize;
            let conflict=(0xf<<(i/4*4)) | (0x1111<<(i%4));
            let include=dp[mask & !conflict] | (1<<i);
            let exclude=dp[mask & (mask-1)];
            dp[mask]=if include.count_ones()>=exclude.count_ones() {include} else {exclude};
            let mut list=(0..16).rev().filter(|i|mask & (1<<i)!=0)
                .map(|i|(Packet{stamp:0,group:i,source:i/4},i)).collect::<Vec<_>>();
            assert_eq!(pick(&mut list,&perms,Mode::Fill,&queues,0),dp[mask]);
        }
    }

    #[test]
    fn score_cutoffs_and_deadlines() {
        let perms=permutations();
        let mut queues=vec![Queue::new();16];
        let mut list=vec![];
        for (i,n) in [(0,2),(1,22),(4,1),(5,18)] {
            let p=Packet{stamp:0,group:i,source:i/4};
            list.push((p,i));
            for _ in 0..n {queues[i].push(Reverse(p));}
        }
        let eval=|q:&[Queue],age|pick(&mut list.clone(),&perms,Mode::Capped(12),q,age);
        assert_eq!(eval(&queues,11),0b010010);
        assert_eq!(eval(&queues,12),0b100001);
        let extra=queues[0].peek().copied().unwrap();
        queues[0].push(extra); // Saturation at 20 makes this a tie.
        assert_eq!(eval(&queues,11),0b100001);
        let mut q=queues[0].clone();
        assert!(first(&mut q,62).is_some());
        assert!(first(&mut q,63).is_none());
    }

    #[test]
    fn schedule_sum_and_cyclic_age() {
        let mut ages=vec![0u8;180];
        ages[1]=10;
        ages[89]=72;
        assert_eq!(totals(&ages),Totals{done:2,worst:0,run:90,empty:1,
            stale:PERIOD+8872-270,peak:8872,gap:8862});
    }
}
