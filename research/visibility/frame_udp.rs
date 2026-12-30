//! Loopback only. One command writes one second of per-packet timings, no wall-clock data.
#[allow(dead_code)]
#[path="frame_codec.rs"]
pub(crate) mod frame_codec;
use frame_codec::*;
use std::io::{BufWriter,Write,ErrorKind};
use std::fs::File;
use std::net::UdpSocket;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration,Instant};
use std::thread;

const GROUPS: usize = 1250;
const N: usize = GROUPS*8;
const PREFIX: usize = 12;

fn origin(slot: usize) -> Anchor {
    Anchor {slot:slot as u16,epoch:1,metres:[0;3]}
}

pub(crate) fn sample(k: usize,hz: usize) -> Frame {
    let (tick,slot) = (k/N,k%N);
    let t = tick as f32/hz as f32;
    let theta = 0.03125*slot as f32+t;
    let (s,c) = theta.sin_cos();
    let x = (slot%100) as f32*0.5-25.+0.1*s;
    let z = (slot/100) as f32*0.5-25.+t;
    Frame {seq:((slot as u64)<<32)+tick as u64,
           micros:(1<<54)+slot as u64*100_000_000+tick as u64*1_000_000/hz as u64,
           parts:[
               [x,1.6,z, 0.,s,0.,c],
               [x-0.3,1.3+0.25*s,z+0.1, s,0.,c,0.],
               [x+0.3,1.3-0.25*s,z+0.2, 0.5*c,0.5*s,0.8660254*s,0.8660254*c],
           ]}
}

fn phases(hz: usize, plan: u8) -> Vec<usize> {
    if plan==0 {
        return (0..GROUPS).map(|g|2*(g/25)+usize::from(g%25>=12)).collect();
    }
    let text = if plan==2 {include_str!("low-slots.csv")} else if hz==60 {include_str!("adaptive-60.csv")} else {include_str!("adaptive-90.csv")};
    let mut bins = Vec::with_capacity(GROUPS);
    let prefix = format!("{hz},");
    let line = text.lines().find(|row|row.starts_with(&prefix) && row.split(',').nth(2)==Some("1250")).unwrap();
    let sample = line.split(',').nth(4).unwrap();
    assert_eq!(sample.len(),200);
    for t in 0..100 {
        let n = usize::from_str_radix(&sample[2*t..2*t+2],16).unwrap();
        bins.extend(std::iter::repeat(t).take(n));
    }
    assert_eq!(bins.len(),GROUPS);
    bins
}

fn nominal(i: usize,hz: usize,phases: &[usize]) -> u64 {
    ((i/GROUPS*100+phases[i%GROUPS])*1_000_000/(hz/10)) as u64
}

pub(crate) fn write(w: &mut [u8],i: usize,width: usize,frames: &[Frame],fast: bool) {
    w[..4].copy_from_slice(&[b'O',b'F',1,width as u8]);
    w[4..8].copy_from_slice(&1u32.to_le_bytes());
    w[8..12].copy_from_slice(&((i/GROUPS) as u32).to_le_bytes());
    for (j,part) in w[PREFIX..].chunks_exact_mut(width).enumerate() {
        let slot = i%GROUPS*8+j;
        let f = &frames[i*8+j];
        if width==50 {
            let encoder = if fast {pack_fast} else {pack};
            encoder(f,origin(slot),Tier::B,part).unwrap();
        } else {
            part[..2].copy_from_slice(&(slot as u16).to_le_bytes());
            part[2..].copy_from_slice(&f.raw());
        }
    }
}

pub(crate) fn read(w: &[u8],hz: usize,width: usize,fast: bool) -> Option<(usize,[Frame;8])> {
    if w.len()!=PREFIX+width*8 || w[..8]!=[b'O',b'F',1,width as u8,1,0,0,0] {return None}
    let tick = u32::from_le_bytes(w[8..12].try_into().ok()?) as usize;
    let start = PREFIX+usize::from(width==50);
    let slot = u16::from_le_bytes(w[start..start+2].try_into().ok()?) as usize;
    if slot>=N || slot%8!=0 || tick>=hz {return None}
    let mut result = [Frame {seq:0,micros:0,parts:[[0.;7];3]};8];
    for (j,part) in w[PREFIX..].chunks_exact(width).enumerate() {
        result[j] = if width==50 {
            let decoder = if fast {unpack_fast} else {unpack};
            let (Tier::B,f) = decoder(part,origin(slot+j)).ok()? else {return None};
            f
        } else {
            if part[..2]!=((slot+j) as u16).to_le_bytes() {return None}
            Frame::read(&part[2..]).ok()?
        };
    }
    Some((tick*GROUPS+slot/8,result))
}

fn global_index(j: usize,lane: usize,lanes: usize) -> usize {j*lanes+lane}

fn pair(hz: usize,width: usize,fast: bool,bins: &[usize],frames: &[Frame],
        base: Instant,lane: usize,lanes: usize) -> (Vec<[u64;2]>,Vec<u64>,[u64;3]) {
    let count = GROUPS*hz/lanes;
    let mut calls = vec![[0u64;2];count];
    let mut seen = vec![0u64;count];
    let mut bad = 0u64;
    let mut duplicate = 0u64;
    let mut failures = 0u64;
    let sender = UdpSocket::bind("127.0.0.1:0").unwrap();
    let recv = UdpSocket::bind("127.0.0.1:0").unwrap();
    sender.connect(recv.local_addr().unwrap()).unwrap();
    recv.connect(sender.local_addr().unwrap()).unwrap();
    recv.set_read_timeout(Some(Duration::from_millis(20))).unwrap();
    let done = AtomicBool::new(false);
    let stamp = ||base.elapsed().as_nanos() as u64;
    thread::scope(|scope| {
        let handle = scope.spawn(|| {
            let mut stop = None;
            let mut buffer = [0u8;1201];
            loop {
                if done.load(Ordering::Acquire) {
                    let end = stop.get_or_insert_with(||Instant::now()+Duration::from_millis(150));
                    if Instant::now()>=*end {break;}
                }
                let n = match recv.recv(&mut buffer) {
                    Ok(n) => n,
                    Err(e) if matches!(e.kind(),ErrorKind::WouldBlock|ErrorKind::TimedOut) => continue,
                    Err(e) => panic!("{e}"),
                };
                let Some((i,decoded)) = read(&buffer[..n],hz,width,fast) else {bad+=1;continue};
                let at = stamp();
                assert_eq!(i%lanes,lane);
                if seen[i/lanes]!=0 {duplicate+=1;continue}
                for (j,f) in decoded.iter().enumerate() {
                    let src = &frames[i*8+j];
                    assert_eq!((src.seq,src.micros),(f.seq,f.micros));
                    if width==102 {assert_eq!(src,f)}
                    else {
                        for (a,b) in src.parts.iter().zip(f.parts) {
                            for k in 0..3 {assert!((a[k]-b[k]).abs()<=1./1024.)}
                            let dot: f64 = (3..7).map(|k|f64::from(a[k])*f64::from(b[k])).sum();
                            assert!(dot.abs()>0.999998);
                        }
                    }
                }
                seen[i/lanes]=at;
            }
        });
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let mut bytes = [0u8;1200];
            let w = &mut bytes[..PREFIX+width*8];
            let mut prev = None;
            for (i,pair) in calls.iter_mut().enumerate() {
                let i = global_index(i,lane,lanes);
                let target = nominal(i,hz,bins);
                if prev!=Some(target) {
                    let wait = base+Duration::from_nanos(target);
                    while let Some(d) = wait.checked_duration_since(Instant::now()) {
                        thread::sleep(d.min(Duration::from_micros(250)));
                    }
                    prev = Some(target);
                }
                write(w,i,width,frames,fast);
                pair[0]=stamp();
                match sender.send(w) {
                    Ok(n) => {pair[1]=stamp();assert_eq!(n,w.len())}
                    Err(_) => {failures+=1}
                }
            }
        }));
        done.store(true,Ordering::Release);
        handle.join().unwrap();
        if let Err(e) = result {std::panic::resume_unwind(e)}
    });
    (calls,seen,[failures,bad,duplicate])
}

fn measure(hz: usize,width: usize,output: File,plan: u8,fast: bool,lanes: usize) {
    let bins = phases(hz,plan);
    let frames: Vec<_> = (0..hz*N).map(|i|sample(i,hz)).collect();
    for f in &frames {f.check().unwrap()}
    let base = Instant::now()+Duration::from_millis(100);
    let run = |lane|pair(hz,width,fast,&bins,&frames,base,lane,lanes);
    let traces = if lanes==1 {vec![run(0)]} else {
        thread::scope(|scope| {
            let other = scope.spawn(||run(1));
            vec![run(0),other.join().unwrap()]
        })
    };
    let mut out = BufWriter::new(output);
    for i in 0..GROUPS*hz {
        let (calls,seen,_) = &traces[i%lanes];
        let [a,b] = calls[i/lanes];
        for x in [a,b,seen[i/lanes]] {out.write_all(&x.to_le_bytes()).unwrap()}
    }
    out.flush().unwrap();
    let sum = |k:usize|traces.iter().map(|t|t.2[k]).sum::<u64>();
    println!("{hz},{width},{},{},{}",sum(0),sum(1),sum(2));
}

fn main() {
    let mut args: Vec<_> = std::env::args_os().collect();
    let dual = args.len()>=5 && args.last().unwrap()=="dual";
    if dual {args.pop();}
    let fast = args.len()>=5 && args.last().unwrap()=="fast";
    if fast {args.pop();}
    assert!(args.len()==4 || (args.len()==5 && (args[4]=="adaptive" || args[4]=="low")),
            "arguments: 60|90 50|102 new_output_file [adaptive|low] [fast] [dual]");
    let hz = args[1].to_str().unwrap().parse().unwrap();
    let width = args[2].to_str().unwrap().parse().unwrap();
    assert!(matches!(hz,60|90) && matches!(width,50|102));
    let plan = if args.len()==4 {0} else if args[4]=="adaptive" {1} else {2};
    measure(hz,width,File::create_new(&args[3]).unwrap(),plan,fast,if dual {2} else {1})
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn both_lanes_keep_the_original_slot_and_tick() {
        for hz in [60,90] {
            let bins = phases(hz,2);
            let mut counts = vec![0;hz*GROUPS];
            for lane in 0..2 {
                for j in 0..hz*GROUPS/2 {
                    let i = global_index(j,lane,2);
                    assert_eq!(i%GROUPS%2,lane);
                    assert_eq!(i/2,j);
                    assert_eq!(global_index(i,0,1),i);
                    assert_eq!(nominal(i,hz,&bins),((i/GROUPS*100+bins[i%GROUPS])*1_000_000/(hz/10)) as u64);
                    counts[i]+=1;
                }
            }
            assert!(counts.iter().all(|&c|c==1));
        }
    }
    #[test]
    fn malformed_and_edges() {
        for hz in [60,90] {
            for width in [50,102] {
                let mut w = vec![0;PREFIX+8*width];
                let f: Vec<_> = (0..8).map(|k|sample(k,hz)).collect();
                write(&mut w,0,width,&f,false);
                let (group,got) = read(&w,hz,width,true).unwrap();
                assert_eq!(group,0);
                assert_eq!(got[7].seq,f[7].seq);
                assert!(read(&w[..w.len()-1],hz,width,false).is_none());
                let slot = PREFIX+width+usize::from(width==50);
                w[slot]=9;
                assert!(read(&w,hz,width,true).is_none());
                let bins = phases(hz,u8::from(width==50));
                for k in 0..hz*GROUPS {
                    let t=nominal(k,hz,&bins);
                    assert!(t<1_000_000_000);
                    if k!=0 {assert!(t>=nominal(k-1,hz,&bins))}
                }
            }
        }
    }
}
