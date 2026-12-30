//! Deterministic, virtual-time packet replay at 1 Gbit/s. No network or file I/O.
//! Run: rustc --edition=2021 -O replay_egress.rs && ./replay_egress
mod egress_queue;
use egress_queue::{Batch, Egress};
use std::time::Instant;

// Units are thirds of one nanosecond. Every byte occupies exactly 24 units.
const MS: u64 = 3_000_000;
const CYCLE: u64 = 1000*MS;
const FRIEND: u64 = 50*MS/3;
const GUARD: [u64; 10] = [20,24,25,23,22,23,21,22,22,25];
const SIZE: usize = 4;

#[derive(Clone, Copy)]
struct Setting {
    paced: bool,
    response: u32,
    reserve_us: u64,
    flows: u32,
}

#[derive(Clone, Copy)]
struct Model {
    setting: Setting,
    // depth 0 is the origin region. For depth 6, outgoing step 7
    // includes an extra child in an early group.
    depth: usize,
    odd: bool,
    offset_ms: u64,
    friend_origin: u64,
}

#[derive(Clone, Copy)]
struct Release {
    at: u64,
    packet: Batch<usize>,
}

impl Model {
    // Derive both directed counts from upper-prefix depth and group parity.
    // The two trees use opposite halves of the nine subtrees in each group.
    fn cross(self, lane: usize, hop: usize) -> (u32, u32) {
        let branches = if self.odd ^ (lane == 1) { 4 } else { 5 };
        match hop {
            1..=6 => {
                let sent = if self.depth+1 == hop {
                    if hop == 1 { 9 } else { 10 }
                } else { 0 };
                (sent, u32::from(self.depth == hop))
            }
            7 if self.depth == 6 => (branches+1, branches),
            7 => (0,9),
            8..=10 => {
                let both = branches*10u32.pow((hop-7) as u32);
                (both, both)
            }
            _ => unreachable!(),
        }
    }

    fn cycle(self) -> Vec<Release> {
        let mut list = vec![];
        let conf = self.setting;
        let mut emit = |period: u64, phase: u64, window: u64, count: u32, bytes: u32, key: usize| {
            if count == 0 || bytes == 0 { return; }
            assert_eq!(CYCLE%period, 0);
            let mut at = phase%period;
            while at < CYCLE {
                let packet = Batch { key, count, bytes, deadline: at+window };
                list.push(Release { at: at+conf.reserve_us*3000, packet });
                at += period;
            }
        };
        let period = if conf.paced { 40*MS } else { 25*MS };
        for lane in 0..2 {
            let mut start = if conf.paced && lane == 1 { 20 } else { 0 };
            for step in 1..=10 {
                let (out, reverse) = self.cross(lane, step);
                let duration = if conf.paced { GUARD[step-1] } else { 25 };
                emit(period, start*MS, (duration-5)*MS, out, 160, 0);
                start += duration;
                let reply = if conf.paced { 35-duration } else { 45-duration };
                emit(period, start*MS, reply*MS, reverse, conf.response, 1);
                if lane == 0 {
                    let up = (10-step as u64)*25 + self.offset_ms;
                    let down = (9+step as u64)*25 + self.offset_ms;
                    emit(500*MS, up*MS, 20*MS, reverse, 64, 2);
                    emit(500*MS, down*MS, 20*MS, out, 64, 2);
                }
            }
        }
        emit(FRIEND, self.friend_origin, 8*MS, conf.flows, 160, 3);
        list.sort_by_key(|r| r.at);
        list
    }
}

#[derive(Default, Debug)]
struct Stats {
    sent: [u64; SIZE],
    late: [u64; SIZE],
    max_late: u64,
    peak: (usize, u64, u64),
}

impl Stats {
    fn add(&mut self, other: &Self) {
        for k in 0..SIZE {
            self.sent[k] += other.sent[k];
            self.late[k] += other.late[k];
        }
        self.max_late = self.max_late.max(other.max_late);
        self.peak.0 = self.peak.0.max(other.peak.0);
        self.peak.1 = self.peak.1.max(other.peak.1);
        self.peak.2 = self.peak.2.max(other.peak.2);
    }

    fn misses(&self) -> u64 { self.late.iter().sum() }
}

fn replay(m: Model, cycles: usize) -> Stats {
    let jobs = m.cycle();
    let mut q = Egress::new(256, 100_000, 16_000_000);
    let mut stats = Stats::default();
    let mut expected = [0; SIZE];
    let mut arrivals = (0..cycles).flat_map(|i| jobs.iter().copied().map(move |mut r| {
        r.at += i as u64*CYCLE;
        r.packet.deadline += i as u64*CYCLE;
        r
    })).peekable();
    let mut t = 0;
    loop {
        if q.peek().is_none() {
            if let Some(next) = arrivals.peek() { t = t.max(next.at); } else { break; }
        }
        while arrivals.peek().is_some_and(|e| e.at <= t) {
            let packet = arrivals.next().unwrap().packet;
            expected[packet.key] += u64::from(packet.count);
            q.submit_ready(packet).expect("admission failed during verification");
            let (len, count, bytes) = q.buffered();
            stats.peak.0 = stats.peak.0.max(len);
            stats.peak.1 = stats.peak.1.max(count);
            stats.peak.2 = stats.peak.2.max(bytes);
        }
        // No cancellation, coalescing or retries. Every late packet is still charged.
        q.try_dispatch(|p| {
            t += 24*u64::from(p.bytes);
            stats.sent[p.key] += 1;
            if t > p.deadline {
                stats.late[p.key] += 1;
                stats.max_late = stats.max_late.max(t-p.deadline);
            }
            Ok::<(), ()>(())
        }).unwrap().expect("empty dispatcher");
    }
    assert_eq!(q.buffered(), (0,0,0));
    assert_eq!(expected, stats.sent);
    stats
}

fn regions() -> impl Iterator<Item=(usize, bool)> {
    (0..=6).flat_map(|d| [false,true].into_iter()
        .filter(move |&odd| d != 0 || odd).map(move |odd| (d, odd)))
}

fn main() {
    let settings = [
        (true, 6, 0, 6249), (true, 64, 0, 5515),
        (false, 6, 0, 4128), (false, 64, 0, 1611),
        (true, 6, 1000, 5467), (true, 64, 1000, 5030),
        (false, 6, 1000, 3868), (false, 64, 1000, 829),
    ];
    let mut all = Stats::default();
    let start = Instant::now();
    println!("mode,reply,guard_us,flows,stage,ack,feedback,friends,late,max_batches,max_packets,max_bytes");
    for (paced, response, reserve_us, flows) in settings {
        let setting = Setting { paced, response, reserve_us, flows };
        let mut line = Stats::default();
        for (depth, odd) in regions() {
            for friend_origin in [0, 3, 482*MS, 998*MS] {
                let m = Model { setting, depth, odd, offset_ms:14, friend_origin };
                line.add(&replay(m, 2));
            }
        }
        assert_eq!(line.misses(), 0);
        all.add(&line);
        println!("{},{response},{reserve_us},{flows},{},{},{},{},{},{},{},{}",
                 if paced { "T" } else { "D" }, line.sent[0], line.sent[1], line.sent[2],
                 line.sent[3], line.misses(), line.peak.0, line.peak.1, line.peak.2);
    }
    eprintln!("{} virtual packets in {:?}, peak {:?}", all.sent.iter().sum::<u64>(),
              start.elapsed(), all.peak);
    // Counterexamples on region 2. Here the A tree has five remote branches.
    for (paced, response, reserve_us, flows, offset_ms, friend_origin) in [
        (false,64,0,0,0,0), (true,64,0,4996,0,998*MS),
        (true,6,0,6250,14,3), (true,64,0,5516,14,482*MS),
        (false,6,0,4129,14,0), (false,64,0,1612,14,0),
        (false,64,1000,830,14,0),
    ] {
        let setting = Setting { paced, response, reserve_us, flows };
        let m = Model { setting, depth:1, odd:false, offset_ms, friend_origin };
        let fail = replay(m,2);
        eprintln!("{} reply={response} reserve={reserve_us} K={flows} start={offset_ms} late={:?} max_ns={:.3}",
                  if paced { "T" } else { "D" }, fail.late, fail.max_late as f64/3.);
        assert!(fail.misses() > 0);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn directed_volume() {
        assert_eq!(regions().count(), 13);
        for (depth, odd) in regions() {
            let setting = Setting { paced:true, response:64, reserve_us:0, flows:0 };
            let m = Model { setting, depth, odd, offset_ms:14, friend_origin:0 };
            let out: u32 = (1..=10).flat_map(|h| [0,1].map(|i| m.cross(i,h).0)).sum();
            let back: u32 = (1..=10).flat_map(|h| [0,1].map(|i| m.cross(i,h).1)).sum();
            assert_eq!(out, back);
            assert_eq!(out, if depth == 0 {10008} else if depth == 6 {10001} else {10010});
        }
    }
    #[test]
    fn adverse_phase() {
        let setting = Setting { paced:false, response:64, reserve_us:0, flows:0 };
        let mut m = Model { setting, depth:1, odd:false, offset_ms:0, friend_origin:0 };
        assert!(replay(m,1).misses() > 0);
        m.offset_ms = 14;
        m.setting.flows = 1611;
        assert_eq!(replay(m,1).misses(),0);
        m.setting.flows += 1;
        assert!(replay(m,1).misses() > 0);
    }
}
