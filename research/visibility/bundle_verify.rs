//! Verify each bundle reservation using whole packets, at both ends.
#[allow(dead_code)]
#[path="dual_runtime.rs"]
mod runtime;
#[allow(dead_code)]
mod pose_wire;
use runtime::{Kind,Plan};

fn slots(lag:u32) {
    // Repeating table, measured in thirds of a nanosecond from the original
    // sampling epoch. Undo the +1 ms change of epoch; retain all 1,580 colours.
    let line = include_str!("bundle-inputs.csv").lines()
        .find(|x| x.starts_with("40,60,1,")).unwrap();
    let phases = if lag == 3 {
        line.split(',').skip(6).map(|v|v.parse().unwrap()).collect()
    } else {
        let prefix = format!("{lag},");
        include_str!("trunk-inputs.csv").lines().find(|x|x.starts_with(&prefix)).unwrap()
            .split(',').skip(1).map(|v|v.parse().unwrap()).collect()
    };
    let p = Plan {mbps:1000, allowance_ms:1, reply_bytes:64, action_bytes:168,fold:false,phases};
    let cal = p.compile_staged(lag-3).unwrap();
    for (r,kind,bytes) in cal.iter() {
        if let Kind::Action(first) = kind {
            for i in 0..r.count {
                let at = r.at+u64::from(i)*u64::from(bytes)*cal.unit;
                assert_eq!(at%1000,0);
                println!("{},{}",(at/1000+3_000_000)%1_500_000_000,first+r.first+i);
            }
        }
    }
}

fn main() {
    if std::env::args().nth(1).as_deref()==Some("--slots") {return slots(std::env::args().nth(2).map(|s|s.parse().unwrap()).unwrap_or(3));}
    println!("header,hz,J,classes,per_packet,quota,bytes,runs,opportunities,min_ticks");
    for line in include_str!("bundle-inputs.csv").lines() {
        let a: Vec<u32> = line.split(',').map(|v|v.parse().unwrap()).collect();
        let [h,hz,delay,d,g,k] = a[..6] else {unreachable!()};
        assert_eq!(k,a[6..].iter().sum::<u32>());
        let size = h+g*pose_wire::Format::Compact.width() as u32;
        let mut keys: Vec<u32> = (0..d).collect();
        keys.resize(10_000,0);
        let reserved = pose_wire::partition(&keys,g as usize).unwrap();
        assert_eq!(reserved.len(),k as usize);
        let mut other = keys.clone();
        other[9999] = d;
        assert!(pose_wire::partition(&other,g as usize).unwrap().len() > reserved.len());
        let p = Plan {mbps:1000, allowance_ms:delay, reply_bytes:64,
                      action_bytes:size, fold:false, phases:a[6..].to_vec()};
        let cal = match hz {60=>p.compile(),90=>p.compile90(false),_=>unreachable!()}.unwrap();
        let mut charges = vec![0;k as usize];
        let mut total = 0;
        for (r,kind,bytes) in cal.iter() {
            total += r.count;
            if let Kind::Action(first) = kind {
                assert_eq!(bytes,size);
                for i in 0..r.count {charges[(first+r.first+i) as usize]+=1;}
            }
        }
        assert!(charges.iter().all(|&n|n==hz/2));
        println!("{h},{hz},{delay},{d},{g},{k},{size},{},{total},{}",
                 cal.iter().count(),cal.slack.iter().min().unwrap());
    }
}
