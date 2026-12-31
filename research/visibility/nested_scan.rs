//! Replay the real calendar through the reader. Optionally visit every logical
//! pair; this is an arithmetic test, with no clients, sockets or load model.
mod nested_calendar;
use nested_calendar::{paired_seat,Class,Grant,Nested,HALF,REGIONS,SEATS};
use std::{env,fs,hint::black_box,path::Path};

const T:usize = 9000;
const K:usize = 1250;

fn sweep() {
    let limit = SEATS/2;
    let mut sum = 0u128;
    let mut pairs = 0u64;
    for id in 0..limit {
        // Require each mapping to run even with optimizations enabled.
        let other = paired_seat(black_box(id)).unwrap();
        assert!(other>=limit && other<SEATS);
        assert_eq!(id%10_000,other%10_000);
        let g = (id/8)%1250;
        assert_eq!((other/10_000+500_000-id/10_000)%500_000,g);
        assert_eq!(paired_seat(black_box(other)),Some(id));
        sum += u128::from(other);
        pairs += 1;
    }
    assert_eq!(sum,u128::from(limit)*u128::from(limit+SEATS-1)/2);
    println!("pairs,{pairs},seats,{SEATS},right_sum,{sum}");
}

fn scan(prior:&Path,root:&Path,gate:&str) {
    let file = |name:&str| fs::read(root.join(name)).unwrap();
    let common = |name:&str| {
        let bytes = file(name);
        assert_eq!(bytes,fs::read(prior.join(name)).unwrap());
        bytes
    };
    let phases = common("phases.bin");
    let slots = common("slots.bin");
    let lag = common(&format!("{gate}-rotated-bounds.bin"));
    let carry:Vec<u16> = String::from_utf8(common("carry.txt")).unwrap()
        .split_whitespace().map(|x|x.parse().unwrap()).collect();
    let name = format!("{gate}-rotated.bin");
    let old = fs::read(prior.join(&name)).unwrap();
    let new = file(&name);
    let calendar = Nested::new(1,&old,&new,&phases,&slots,&carry,&lag).unwrap();
    assert!(calendar.request(REGIONS,0,0).is_none());
    let mut primary = vec![0u32;K];
    let mut optional = vec![0u32;K];
    let mut cold = vec![false;K*90];
    let mut warm = vec![false;K*90];
    let mut mixed = vec![0u32;K];
    let mut seen = 0;
    for t in 0..(2*T+62) {
        let tick = t as u64;
        let n = slots[t%T];
        assert!(calendar.request(0,tick,n).is_none());
        for k in 0..n {
            let Some(req) = calendar.request(HALF-1,tick,k) else {continue};
            let g = req.pair.group as usize;
            let r = req.nominal as usize;
            assert_eq!(r%100,phases[g] as usize);
            let id = (r%T)/100*K+g;
            if r>=2*T {continue}
            assert!(t>=r+usize::from(lag[id]) && t<r+63);
            let back = calendar.request(req.pair.right,tick,k).unwrap();
            assert_eq!(back.pair,req.pair);
            assert_eq!(back.nominal,req.nominal);
            assert_eq!(back.class,req.class);
            assert_ne!(back.source,req.source);
            let sent = if r<T {&mut cold} else {&mut warm};
            assert!(!sent[id]);sent[id]=true;
            if r>=T {continue}
            seen+=1;
            if req.class==Class::Required {primary[g]+=1} else {optional[g]+=1}
            for a in [false,true] {
                for b in [false,true] {
                    let grant = Grant{request:req,send_mask:255,receive_mask:255,
                                      sender_half:a,receiver_half:b};
                    assert_eq!(req.permitted(&grant,r as u64),t-r<54 || a&&b);
                    assert!(!req.permitted(&grant,r as u64+T as u64));
                }
            }
            // A reproducible changing subset, always masking the same slot.
            let permit = Grant{request:req,send_mask:255,receive_mask:255,
                               sender_half:(r/100+g)%2==0,receiver_half:req.pair.right%3!=0};
            if req.permitted(&permit,req.nominal) {mixed[g]+=1}
        }
    }
    assert_eq!(cold,warm);
    let base:u32=primary.iter().sum();
    let extra:u32=optional.iter().sum();
    assert_eq!(base+extra,seen);
    assert!(mixed.iter().enumerate().all(|(g,&n)|primary[g]<=n && n<=primary[g]+optional[g]));
    let floor = *primary.iter().min().unwrap();
    let mixed_floor = *mixed.iter().min().unwrap();
    let full_floor = (0..K).map(|i|primary[i]+optional[i]).min().unwrap();
    let front = if gate=="early" {(106932,838,79)} else {(107430,686,80)};
    assert_eq!((base,extra,floor),front);
    assert_eq!((floor,mixed_floor),(full_floor,full_floor));
    println!("{gate},{base},{extra},{},{seen},{floor},{mixed_floor},{full_floor},{},{}",
             mixed.iter().sum::<u32>(),optional[244],optional[246]);
}

fn main() {
    let args:Vec<_>=env::args().skip(1).collect();
    if args==["--seats"] {return sweep()}
    assert!(args.len()==2,"nested_scan SPREAD_1000 NESTED or --seats");
    println!("gate,base,optional,mixed,full,base_min,mixed_min,full_min,extra244,extra246");
    for gate in ["early","original"] {
        scan(Path::new(&args[0]),Path::new(&args[1]),gate);
    }
}
