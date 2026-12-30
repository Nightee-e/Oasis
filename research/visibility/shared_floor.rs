//! Offline per-group delivery floor at the maximum total. All jobs have
//! equal charge. A binary interval tree avoids expanding every eligibility edge.
use std::{collections::VecDeque,env,fs,path::Path};

const K:usize=1250;
const JOBS:usize=K*90;
const T:usize=9000;
const S:usize=0;
const Z:usize=1;
const G:usize=2;
const J:usize=G+K;
const TREE:usize=J+JOBS;
const LEAVES:usize=16384;
const BLOCKS:usize=TREE+2*LEAVES;
const INF:i32=1_000_000;

#[derive(Clone,Copy)]
struct Arc {to:u32,rev:u32,left:i32}
struct Graph {
    a:Vec<Vec<Arc>>,
    dist:Vec<usize>,
    next:Vec<usize>,
}

impl Graph {
    fn new(n:usize)->Self {
        Self{a:vec![vec![];n],dist:vec![0;n],next:vec![0;n]}
    }
    fn edge(&mut self,u:usize,v:usize,c:i32) {
        let (i,j)=(self.a[u].len(),self.a[v].len());
        self.a[u].push(Arc{to:v as u32,rev:j as u32,left:c});
        self.a[v].push(Arc{to:u as u32,rev:i as u32,left:0});
    }
    fn levels(&mut self)->bool {
        self.dist.fill(usize::MAX);
        self.dist[S]=0;
        let mut q=VecDeque::from([S]);
        while let Some(i)=q.pop_front() {
            if self.dist[i]>=self.dist[Z] {continue}
            for edge in &self.a[i] {
                let j=edge.to as usize;
                if edge.left>0 && self.dist[j]==usize::MAX {
                    self.dist[j]=self.dist[i]+1;
                    q.push_back(j);
                }
            }
        }
        self.dist[Z]!=usize::MAX
    }
    fn send(&mut self,u:usize,amount:i32)->i32 {
        if u==Z {return amount}
        let mut sent=0;
        while self.next[u]<self.a[u].len() && sent<amount {
            let k=self.next[u];
            let arc=self.a[u][k];
            let v=arc.to as usize;
            if arc.left>0 && self.dist[v]==self.dist[u]+1 {
                let more=self.send(v,arc.left.min(amount-sent));
                if more!=0 {
                    self.a[u][k].left-=more;
                    self.a[v][arc.rev as usize].left+=more;
                    sent+=more;
                    continue;
                }
            }
            self.next[u]+=1;
        }
        sent
    }
    fn increase(&mut self)->usize {
        let mut total=0;
        while self.levels() {
            self.next.fill(0);
            total+=self.send(S,INF);
        }
        total as usize
    }
    fn span(&mut self,job:usize,lo:usize,hi:usize) {
        let (mut a,mut b)=(lo+LEAVES,hi+LEAVES);
        while a<b {
            if a%2==1 {self.edge(job,TREE+a,INF);a+=1}
            if b%2==1 {b-=1;self.edge(job,TREE+b,INF)}
            a/=2;b/=2;
        }
    }
    fn used_tree_edge(&mut self,u:usize)->Option<usize> {
        for arc in &self.a[u] {
            let v=arc.to as usize;
            if v<=u || v<TREE || v>=BLOCKS {continue}
            let r=arc.rev as usize;
            if self.a[v][r].left>0 {
                self.a[v][r].left-=1;
                return Some(v)
            }
        }
        None
    }
    fn extract(mut self,slots:&[u8])->Vec<u16> {
        let mut groups=vec![Vec::new();slots.len()];
        for i in 0..JOBS {
            if let Some(mut v)=self.used_tree_edge(J+i) {
                while v<TREE+LEAVES {v=self.used_tree_edge(v).unwrap();}
                groups[v-TREE-LEAVES].push((i%K) as u16);
            }
        }
        let mut plan=Vec::with_capacity(JOBS);
        for (t,mut row) in groups.into_iter().enumerate() {
            assert!(row.len()<=slots[t] as usize);
            row.resize(slots[t] as usize,2047);
            plan.extend(row);
        }
        assert_eq!(plan.len(),JOBS);
        plan
    }
}

struct Inputs {
    slots:Vec<u8>,
    // One half-open interval per (generation,group), possibly crossing end.
    windows:Vec<(usize,usize)>,
}
impl Inputs {
    fn load(root:&Path,name:&str)->Self {
        let phase=fs::read(root.join("phases.bin")).unwrap();
        let slots=fs::read(root.join("slots.bin")).unwrap();
        let lag=fs::read(root.join(format!("{name}-bounds.bin"))).unwrap();
        assert!(phase.len()==K && phase.iter().all(|&x|x<100));
        assert!(slots.len()==T && slots.iter().map(|&x|x as usize).sum::<usize>()==JOBS);
        assert!(lag.len()==JOBS && lag.iter().all(|&x|x<=62));
        let windows=lag.iter().enumerate().map(|(i,&delay)| {
            let r=i/K*100+usize::from(phase[i%K]);
            (r+usize::from(delay),r+63)
        }).collect();
        Self{slots,windows}
    }
    /// Split nonempty ticks at every effective deadline. All positions in a
    /// piece are equivalent for all jobs. No rounding to a whole tick.
    fn reserve(self,carry:&[usize],micros:usize)->Self {
        const B:usize=13888;
        const PRICE:usize=596;
        let tail=(micros*B*9+999)/1000;
        assert_eq!(carry.len(),T);
        assert!(tail<=9*B);
        let mut ends=Vec::with_capacity(2*JOBS);
        let mut prefix=vec![0];
        for (t,&n) in self.slots.iter().enumerate() {
            assert!(carry[t]<=B && carry[t]+PRICE*usize::from(n)<=B);
            for k in 1..=usize::from(n) {
                ends.push(t*B+carry[t]+k*PRICE);
            }
            prefix.push(ends.len());
        }
        ends.extend_from_within(..);
        for x in &mut ends[JOBS..] {*x+=T*B;}
        let mut cuts=prefix.clone();
        let raw=self.windows.iter().map(|&(a,b)| {
            let lo=prefix[a%T]+a/T*JOBS;
            let hi=ends.partition_point(|&end|end+tail<=b*B).max(lo);
            cuts.push(hi%JOBS);
            (lo,hi)
        }).collect::<Vec<_>>();
        cuts.sort_unstable();
        cuts.dedup();
        let slots=cuts.windows(2).map(|p|u8::try_from(p[1]-p[0]).unwrap()).collect::<Vec<_>>();
        let size=slots.len();
        assert!(size<=LEAVES);
        let bucket=|q:usize| cuts.binary_search(&(q%JOBS)).unwrap()+q/JOBS*size;
        let windows=raw.into_iter().map(|(a,b)|(bucket(a),bucket(b))).collect();
        Self{slots,windows}
    }
    fn make(&self,limit:usize,width:usize)->Graph {
        let mut f=Graph::new(BLOCKS+if width==0 {0} else {JOBS/width});
        for g in 0..K {f.edge(S,G+g,limit as i32)}
        for t in 1..LEAVES {
            f.edge(TREE+t,TREE+2*t,INF);
            f.edge(TREE+t,TREE+2*t+1,INF);
        }
        for (t,&n) in self.slots.iter().enumerate() {
            f.edge(TREE+LEAVES+t,Z,i32::from(n));
        }
        for i in 0..JOBS {
            let (g,cycle)=(i%K,i/K);
            if width==0 {f.edge(G+g,J+i,1)}
            else {
                let block=BLOCKS+cycle/width*K+g;
                if cycle%width==0 {f.edge(G+g,block,1)}
                f.edge(block,J+i,1);
            }
            let (a,b)=self.windows[i];
            let n=self.slots.len();
            if a<n {f.span(J+i,a,b.min(n))}
            if b>n {f.span(J+i,a.max(n)-n,b-n)}
        }
        f
    }
}

fn save(dir:&Path,name:&str,width:usize,f:Graph,slots:&[u8],expected:usize) {
    let plan=f.extract(slots);
    assert_eq!(plan.iter().filter(|&&x|x!=2047).count(),expected);
    let raw=plan.iter().flat_map(|x|x.to_le_bytes()).collect::<Vec<_>>();
    fs::write(dir.join(format!("{name}-{width}.u16")),raw).unwrap();
}

fn solve(data:&Inputs,name:&str,out:&Path,per_position:bool) {
    let mut bound=90;
    let mut cert=vec![];
    let maximum=loop {
        let mut f=data.make(bound,0);
        let got=f.increase();
        if got==bound*K {
            for e in &mut f.a[S] {e.left+=(90-bound) as i32}
            let total=got+f.increase();
            save(out,name,0,f,&data.slots,total);
            break total
        }
        cert=(G..J).chain(TREE+LEAVES..TREE+LEAVES+data.slots.len())
            .map(|i|u8::from(f.dist[i]!=usize::MAX)).collect();
        let count=cert[..K].iter().filter(|&&v|v!=0).count();
        assert!(count>0);
        bound-=(bound*K-got+count-1)/count;
    };
    assert!(bound==90 || !cert.is_empty());
    if per_position && !cert.is_empty() {
        let mut expanded=cert[..K].to_vec();
        for (t,&n) in data.slots.iter().enumerate() {
            expanded.extend(std::iter::repeat(cert[K+t]).take(n as usize));
        }
        assert_eq!(expanded.len(),K+JOBS);
        cert=expanded;
    }
    fs::write(out.join(format!("{name}-cut.bin")),cert).unwrap();
    println!("{name},0,{bound},{maximum}");
    // Try an additional lower bound of one successful update in every
    // nonoverlapping group of w generations. Preserve it on later augmentations.
    for width in [2,3,5,6,9,10,15] {
        let demand=90/width;
        if demand>bound {continue}
        let mut f=data.make(demand,width);
        let mut got=f.increase();
        if got!=K*demand {continue}
        for v in BLOCKS..f.a.len() {
            let e=f.a[v][0];
            assert_eq!(e.left,1);
            assert_eq!(e.to as usize,G+(v-BLOCKS)%K);
            f.a[v][0].left=0;
            f.a[e.to as usize][e.rev as usize].left=(width-1) as i32;
        }
        for e in &mut f.a[S] {e.left+=(bound-demand) as i32}
        got+=f.increase();
        if got!=K*bound {continue}
        for e in &mut f.a[S] {e.left+=(90-bound) as i32}
        got+=f.increase();
        if got!=maximum {continue}
        save(out,name,width,f,&data.slots,maximum);
        println!("{name},{width},{bound},{maximum}");
        break;
    }
}

fn main() {
    let args=env::args_os().collect::<Vec<_>>();
    if args.len()==5 && args[1]=="--tail" {
        let (root,out)=(Path::new(&args[2]),Path::new(&args[4]));
        let carry=fs::read_to_string(&args[3]).unwrap().split_whitespace()
            .map(|n|n.parse::<usize>().unwrap()).collect::<Vec<_>>();
        fs::create_dir(out).unwrap();
        println!("name,width,floor,total");
        for gate in ["early","original"] {
            for us in [1000,500,100,50] {
                let data=Inputs::load(root,&format!("{gate}-rotated")).reserve(&carry,us);
                solve(&data,&format!("{gate}-{us}"),out,true);
            }
        }
        return;
    }
    assert_eq!(args.len(),3,"shared_floor PLANS NEW_FOLDER or --tail PLANS CARRY NEW_FOLDER");
    let (root,out)=(Path::new(&args[1]),Path::new(&args[2]));
    fs::create_dir(out).unwrap();
    println!("name,width,floor,total");
    for gate in ["original","early"] {
        for kind in ["aligned","rotated","uniform"] {
            let name=format!("{gate}-{kind}");
            solve(&Inputs::load(root,&name),&name,out,false);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn second_group_can_reroute_the_first_without_taking_its_delivery() {
        let mut f=Graph::new(6);
        f.edge(S,2,1);
        f.edge(2,4,1);
        f.edge(2,5,1);
        f.edge(3,4,1);
        f.edge(4,Z,1);
        f.edge(5,Z,1);
        assert_eq!(f.increase(),1);
        assert_eq!(f.a[2][1].left,0);
        f.edge(S,3,1);
        assert_eq!(f.increase(),1);
        assert!(f.a[S].iter().all(|e|e.left==0));
        assert_eq!(f.a[2][1].left,1);
        assert_eq!(f.a[2][2].left,0);
        assert_eq!(f.increase(),0);
    }

    #[test]
    fn wrapped_interval_includes_both_ends_and_excludes_late_slot() {
        let mut f=Graph::new(BLOCKS);
        for v in 1..LEAVES {
            f.edge(TREE+v,TREE+2*v,INF);
            f.edge(TREE+v,TREE+2*v+1,INF);
        }
        f.edge(S,J,3);
        f.span(J,T-3,T);
        f.span(J,0,2);
        for t in [T-4,T-3,1,2] {
            f.edge(TREE+LEAVES+t,Z,1);
        }
        assert_eq!(f.increase(),2);
        for t in [T-4,T-3,1,2] {
            let arc=f.a[TREE+LEAVES+t].iter().find(|a|a.to as usize==Z).unwrap();
            assert_eq!(arc.left,if t==T-3 || t==1 {0} else {1});
        }
    }
}
