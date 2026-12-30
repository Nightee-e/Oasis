//! Local-only measurement. No wall clock, external listener or OS tuning.
//! Each file is a sequence of (call_ns, send_return_ns, decode_ns) u64 LE.
//! File order = generation then first slot. 0 means no successful event.
mod pose_wire;
use pose_wire::{encode,partition,Format,Group,Record,LOCAL,HEADER,LIMIT};
use std::io::{BufWriter,ErrorKind,Write};
use std::fs::{File,create_dir};
use std::net::UdpSocket;
use std::sync::atomic::{AtomicBool,Ordering};
use std::time::{Duration,Instant};
use std::path::Path;
use std::thread;

const N: usize = LOCAL as usize;
const FRAMES: usize = 60;
const EPOCH: u32 = 1;

fn schedule(lag: usize) -> Vec<usize> {
    let row = if lag == 3 {
        include_str!("bundle-inputs.csv").lines().find(|line|line.starts_with("40,60,1,")).unwrap()
    } else {
        let prefix = format!("{lag},");
        include_str!("trunk-inputs.csv").lines().find(|s|s.starts_with(&prefix)).unwrap()
    };
    let mut bins = Vec::new();
    for (i,token) in row.split(',').skip(if lag==3 {6} else {1}).enumerate() {
        bins.extend(std::iter::repeat(i).take(token.parse::<usize>().unwrap()));
    }
    assert_eq!(bins.len(),if lag==3 {1580} else {1250});
    bins
}

fn target_ns(tick: usize, phase: usize) -> u64 {
    ((tick*50 + phase) as u64)*1_000_000/3
}

fn samples() -> Vec<Record> {
    (0..N*FRAMES).map(|i| {
        let id = i%N;
        let t = (i/N) as i32;
        let x = (id%100) as i32*600_000-30_000_000+t*21_001;
        let y = 1_600_000+(id as i32%1000)*31+t*99;
        let z = (id/100) as i32*600_000-30_000_000+t*5_003;
        let s = (t-29)*12_109;
        Record {slot:id as u16,pose:[x,y,z,x-301_005,y+s,z+93_712,x+312_893,y-s,z-111_313]}
    }).collect()
}

#[derive(Clone,Copy)]
struct Case { width: usize, format: Format, phased: bool }

fn run(case: Case, rows: &[Record], name: &Path, short: bool) {
    let Case {width,format,phased} = case;
    let groups = partition(&(0..N as u32).map(|i|i/8).collect::<Vec<_>>(),width).unwrap();
    let count = groups.len();
    let mut receivers: Vec<_> = groups.into_iter()
        .map(|slots|Group::new(EPOCH,format,slots).unwrap()).collect();
    let bins = schedule(std::env::args().nth(3).map(|s|s.parse().unwrap()).unwrap_or(3));
    let mut calls = vec![(0u64,0u64);count*FRAMES];
    let mut seen = vec![0u64;count*FRAMES];
    let a = UdpSocket::bind("127.0.0.1:0").unwrap();
    let b = UdpSocket::bind("127.0.0.1:0").unwrap();
    a.connect(b.local_addr().unwrap()).unwrap();
    b.connect(a.local_addr().unwrap()).unwrap();
    b.set_read_timeout(Some(Duration::from_millis(20))).unwrap();
    let done = AtomicBool::new(false);
    let mut worst = 0;
    let mut drops = 0;
    let mut rejected = 0;
    let base = Instant::now()+Duration::from_millis(100);
    let stamp = || base.elapsed().as_nanos() as u64;
    thread::scope(|scope| {
        let handle = scope.spawn(|| {
            let mut raw = [0u8;LIMIT+1];
            let mut finish = None;
            loop {
                if done.load(Ordering::Acquire) {
                    let end = finish.get_or_insert_with(||Instant::now()+Duration::from_millis(150));
                    if Instant::now() >= *end {break;}
                }
                let len = match b.recv(&mut raw) {
                    Ok(len) => len,
                    Err(e) if matches!(e.kind(),ErrorKind::WouldBlock|ErrorKind::TimedOut) => continue,
                    Err(e) => panic!("{e}"),
                };
                if len < HEADER+2 { rejected += 1; continue; }
                let first = u16::from_le_bytes(raw[HEADER..HEADER+2].try_into().unwrap()) as usize;
                if first >= N {rejected += 1;continue;}
                let i = first/width;
                let Ok((tick,decoded)) = receivers[i].read(&raw[..len]) else {
                    rejected += 1;
                    continue;
                };
                let at = stamp();
                let tick = tick as usize;
                assert!(tick<FRAMES && decoded.len()==width);
                let key = tick*count+i;
                assert_eq!(seen[key],0);
                seen[key] = at;
                for r in decoded {
                    for (v,x) in r.pose.iter().zip(rows[tick*N+r.slot as usize].pose) {
                        worst = worst.max(v.abs_diff(x));
                    }
                }
            }
        });
        let mut wire = [0u8;LIMIT];
        let mut planned = None;
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            for tick in 0..FRAMES {
                for i in 0..count {
                    let first = i*width;
                    let phase = if phased {bins[first/8]} else {0};
                    let target = target_ns(tick,phase);
                    if Some(target) != planned {
                        let until = base + Duration::from_nanos(target);
                        while let Some(left) = until.checked_duration_since(Instant::now()) {
                            thread::sleep(if short {left.min(Duration::from_micros(250))} else {left});
                        }
                        planned = Some(target);
                    }
                    let index = tick*N+first;
                    let body = encode(format,EPOCH,tick as u32,&rows[index..index+width],&mut wire).unwrap();
                    let call = stamp();
                    match a.send(body) {
                        Ok(sent) => {
                            calls[tick*count+i] = (call,stamp());
                            assert_eq!(sent,body.len());
                        }
                        Err(_) => {calls[tick*count+i] = (call,0);drops += 1;}
                    }
                }
            }
        }));
        done.store(true,Ordering::Release);
        handle.join().unwrap();
        if let Err(e) = result {std::panic::resume_unwind(e);}
    });
    assert!(worst <= if format==Format::Compact {1000} else {0});
    let mut out = BufWriter::new(File::create_new(name).unwrap());
    for ((a,b),c) in calls.into_iter().zip(seen) {
        for v in [a,b,c] {out.write_all(&v.to_le_bytes()).unwrap();}
    }
    out.flush().unwrap();
    println!("{width},{},{},{drops},{rejected},{worst}",format as u8,phased as u8);
    std::io::stdout().flush().unwrap();
}

fn main() {
    let dest = std::env::args_os().nth(1).expect("new local output folder");
    let path = Path::new(&dest);
    create_dir(path).unwrap();
    let rows = samples();
    if let Some(wait) = std::env::args().nth(2) {
        assert!(matches!(wait.as_str(),"whole"|"short"));
        println!("width,compact,phased,send_failed,rejected,max_error_um");
        run(Case {width:8,format:Format::Compact,phased:true}, &rows,
            &path.join("00.bin"),wait=="short");
        return;
    }
    // Cross the three factors. Reverse the full order for the second pass.
    let order = [0,7,2,5,4,3,6,1];
    println!("width,compact,phased,send_failed,rejected,max_error_um");
    for (i,x) in order.into_iter().chain(order.into_iter().rev()).enumerate() {
        let case = Case {width:if x&1==1 {8} else {1},
            format:if x&2==2 {Format::Compact} else {Format::Raw},phased:x&4==4};
        run(case,&rows,&path.join(format!("{i:02}.bin")),false);
    }
}
