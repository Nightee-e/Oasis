//! Short, negotiated synthetic data runs. No discovery, wildcard or peer fallback.
mod bounds;
#[allow(dead_code)]
#[path = "../../frame_udp.rs"]
mod frame_udp;
mod limit;
mod tunnel;
use frame_udp::frame_codec::{pack_fast, unpack_fast, Anchor, Frame, Tier};
use ring::hmac;
use serde_json::{json, Value};
use std::{
    io,
    net::{Ipv4Addr, SocketAddrV4, UdpSocket},
    sync::atomic::{AtomicBool, AtomicU64, Ordering},
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

type Result<T> = std::result::Result<T, &'static str>;
const NS: u64 = 1_000_000_000;
const END: u64 = 1798690710;

const GROUP: usize = 754;
const FIXTURE: &str = include_str!("../../../../analysis/lan-slots.csv");

struct Config {
    local: SocketAddrV4,
    peer: SocketAddrV4,
    key: [u8; 32],
}
fn endpoint(ip: &Value, port: &Value) -> Result<SocketAddrV4> {
    let ip: Ipv4Addr = ip
        .as_str()
        .ok_or("address")?
        .parse()
        .map_err(|_| "address")?;
    let port = port.as_u64().ok_or("port")?;
    if !ip.is_private() || !(49152..=65535).contains(&port) {
        return Err("range");
    }
    Ok(SocketAddrV4::new(ip, port as u16))
}
fn config() -> Result<Config> {
    let v: Value = serde_json::from_reader(io::stdin()).map_err(|_| "config")?;
    let local = endpoint(&v["ip"], &v["port"])?;
    let peer = endpoint(&v["peer"], &v["remote"])?;
    if local.ip() == peer.ip() || v["id"] != "oasis-lan-T31b" {
        return Err("session");
    }
    let s = v["trial"].as_str().ok_or("trial")?;
    if s.len() != 64 || !s.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err("trial");
    }
    let key = std::array::from_fn(|i| u8::from_str_radix(&s[2 * i..2 * i + 2], 16).unwrap());
    Ok(Config { local, peer, key })
}
fn socket(c: &Config) -> Result<UdpSocket> {
    let u = UdpSocket::bind(c.local).map_err(|_| "bind")?;
    u.set_ttl(1).map_err(|_| "ttl")?;
    u.connect(c.peer).map_err(|_| "peer")?;
    u.set_read_timeout(Some(Duration::from_millis(40)))
        .map_err(|_| "timeout")?;
    Ok(u)
}

#[derive(Clone, Copy)]
struct Slot {
    shift: Option<u64>,
    group: usize,
    sample_at: u64,
    at: u64,
    hz: usize,
    width: usize,
    segment: usize,
    cycle: usize,
}
fn schedule() -> Vec<Slot> {
    let mut v = vec![];
    // Compare fan-in at 90 Hz and the two actual service schedules for eight users.
    for (segment, (hz, width)) in [(34, 8), (45, 8), (90, 8), (90, 1), (90, 2), (90, 4)]
        .into_iter()
        .enumerate()
    {
        let mut ticks = vec![];
        if hz == 90 {
            for c in 0..90 {
                ticks.push((c, c as u64 * NS / 90));
            }
        } else {
            for line in FIXTURE.lines().skip(1) {
                let cols: Vec<_> = line.split(',').collect();
                if hz == 45 || cols[2] == "base" {
                    ticks.push((cols[0].parse().unwrap(), cols[1].parse().unwrap()));
                }
            }
        }
        assert_eq!(ticks.len(), hz);
        for lap in 0..4 {
            for &(cycle, start) in &ticks {
                v.push(Slot {
                    shift: None,
                    group: GROUP,
                    sample_at: (segment as u64 * 4 + lap) * NS + start,
                    at: (segment as u64 * 4 + lap) * NS + start,
                    hz,
                    width,
                    segment,
                    cycle,
                });
            }
        }
    }
    v
}
fn anchor(slot: usize) -> Anchor {
    Anchor {
        slot: slot as u16,
        epoch: 1,
        metres: [0; 3],
    }
}
fn sample(s: Slot, k: usize) -> Frame {
    let id = s.group * 8 + k;
    if let Some(offset) = s.shift {
        // Generate the moving fixture at the newly scheduled capture time.
        // Preserve the nominal generation ID for gap and deadline accounting.
        let micros = (s.sample_at + offset - s.segment as u64 * 8 * NS) / 1000;
        let mut frame = frame_udp::sample(micros as usize * 10_000 + id, 1_000_000);
        frame.seq = ((id as u64) << 32) + s.cycle as u64;
        frame
    } else {
        frame_udp::sample(s.cycle * 10000 + id, 90)
    }
}
fn encode(s: Slot) -> Vec<u8> {
    let mut p = Vec::with_capacity(12 + s.width * 50);
    p.extend_from_slice(b"OF\x01\x32");
    p.extend_from_slice(&1u32.to_le_bytes());
    p.extend_from_slice(&(s.cycle as u32).to_le_bytes());
    p.resize(12 + s.width * 50, 0);
    for (k, buf) in p[12..].chunks_exact_mut(50).enumerate() {
        pack_fast(&sample(s, k), anchor(s.group * 8 + k), Tier::B, buf).unwrap();
    }
    p
}
fn decode(s: Slot, p: &[u8]) -> bool {
    if p.len() != 12 + 50 * s.width
        || &p[..8] != b"OF\x01\x32\x01\0\0\0"
        || p[8..12] != (s.cycle as u32).to_le_bytes()
    {
        return false;
    }
    for (k, buf) in p[12..].chunks_exact(50).enumerate() {
        let Ok((Tier::B, frame)) = unpack_fast(buf, anchor(s.group * 8 + k)) else {
            return false;
        };
        let want = sample(s, k);
        if frame.seq != want.seq || frame.micros != want.micros {
            return false;
        }
        for (x, y) in frame.parts.iter().zip(want.parts) {
            let dot: f64 = (3..7).map(|j| x[j] as f64 * y[j] as f64).sum();
            if dot.abs() <= 0.999998 || (0..3).any(|j| (x[j] - y[j]).abs() > 1. / 1024.) {
                return false;
            }
        }
    }
    true
}
struct Auth {
    key: hmac::Key,
    run: u8,
    mode: u8,
    who: u8,
}
impl Auth {
    fn seal(&self, kind: u8, i: usize, payload: &[u8]) -> Vec<u8> {
        let mut data = vec![self.mode, self.run, self.who, kind];
        data.extend_from_slice(&(i as u16).to_be_bytes());
        data.extend_from_slice(payload);
        data.extend_from_slice(hmac::sign(&self.key, &data).as_ref());
        data
    }
    fn read<'a>(&self, p: &'a [u8]) -> Option<(u8, usize, &'a [u8])> {
        if p.len() < 38 || p[0] != self.mode || p[1] != self.run || p[2] != 1 - self.who {
            return None;
        }
        let (data, tag) = p.split_at(p.len() - 32);
        hmac::verify(&self.key, data, tag).ok()?;
        Some((p[3], u16::from_be_bytes([p[4], p[5]]) as usize, &data[6..]))
    }
}
trait Channel: Send + Sync {
    fn wire(&self) -> u64 {
        unreachable!("meter requires QUIC")
    }
    fn send(&self, p: &[u8]) -> bool;
    fn recv(&self, buf: &mut [u8]) -> Option<usize>;
}
impl Channel for UdpSocket {
    fn send(&self, p: &[u8]) -> bool {
        UdpSocket::send(self, p).ok() == Some(p.len())
    }
    fn recv(&self, buf: &mut [u8]) -> Option<usize> {
        match UdpSocket::recv(self, buf) {
            Ok(n) => Some(n),
            Err(e) => {
                if !matches!(
                    e.kind(),
                    io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock
                ) {
                    thread::sleep(Duration::from_millis(5))
                }
                None
            }
        }
    }
}

fn elapsed(base: Instant) -> u64 {
    base.elapsed().as_nanos() as u64
}
fn wait_until(base: Instant, at: u64) {
    for lead in [6000000, 1500000, 350000, 0] {
        let left = at.saturating_sub(elapsed(base) + lead);
        if left > 0 {
            thread::sleep(Duration::from_nanos(left));
        }
    }
}
fn pct(mut v: Vec<u64>, q: usize) -> Option<u64> {
    if v.is_empty() {
        return None;
    }
    v.sort_unstable();
    Some(v[(v.len() * q - 1) / 100])
}
fn run(socket: &dyn Channel, auth: &Auth) -> Result<()> {
    let capture = matches!(auth.mode, b'Y' | b'Z');
    let bounded = capture || matches!(auth.mode, b'T' | b'V');
    let slots = if capture {
        bounds::captures()
    } else if bounded {
        bounds::schedule()
    } else {
        schedule()
    };
    let base = Instant::now();
    let n = slots.len();
    let mut times = vec![(0u64, 0u64, 0u64, false); n];
    let mut prepared = vec![0u64; n];
    let received: Vec<_> = (0..n).map(|_| AtomicU64::new(0)).collect();
    let acks: Vec<_> = (0..n).map(|_| AtomicU64::new(0)).collect();
    let stamps: Vec<_> = (0..n).map(|_| AtomicU64::new(0)).collect();
    let done = AtomicBool::new(false);
    let ready = AtomicBool::new(false);
    let start = thread::scope(|scope| {
        scope.spawn(|| {
            let mut buf = [0; 1024];
            let mut hello = 0;
            while !done.load(Ordering::Acquire) {
                let Some(len) = socket.recv(&mut buf) else {
                    continue;
                };
                let Some((kind, i, p)) = auth.read(&buf[..len]) else {
                    continue;
                };
                if i >= n {
                    continue;
                }
                match kind {
                    b'H' if p.is_empty() && hello < 650 => {
                        socket.send(&auth.seal(b'R', 0, &[]));
                        hello += 1;
                    }
                    b'R' if p.is_empty() => ready.store(true, Ordering::Release),
                    b'D' if received[i].load(Ordering::Relaxed) == 0 && decode(slots[i], p) => {
                        let at = elapsed(base);
                        received[i].store(at, Ordering::Release);
                        let stamp = at.to_be_bytes();
                        socket.send(&auth.seal(b'A', i, if bounded { &stamp } else { &[] }));
                    }
                    b'A' if p.len() == if bounded { 8 } else { 0 } => {
                        let end = elapsed(base);
                        if acks[i].load(Ordering::Relaxed) == 0 {
                            if bounded {
                                stamps[i].store(
                                    u64::from_be_bytes(p.try_into().unwrap()),
                                    Ordering::Release,
                                );
                            }
                            acks[i].store(end, Ordering::Release);
                        }
                    }
                    _ => {}
                }
            }
        });
        while !ready.load(Ordering::Acquire) && elapsed(base) < 150 * NS {
            socket.send(&auth.seal(b'H', 0, &[]));
            for _ in 0..25 {
                if ready.load(Ordering::Acquire) {
                    break;
                }
                thread::sleep(Duration::from_millis(10));
            }
        }
        if !ready.load(Ordering::Acquire) {
            done.store(true, Ordering::Release);
            return Err("no handshake");
        }
        let start = elapsed(base) + NS / 2;
        for (i, &s) in slots.iter().enumerate() {
            let due = start + s.at;
            let capture_due = s.shift.map_or(due, |d| start + s.sample_at + d);
            wait_until(base, capture_due);
            let call = elapsed(base);
            let msg = auth.seal(b'D', i, &encode(s));
            prepared[i] = elapsed(base);
            if capture {
                wait_until(base, due);
            }
            let after = if capture { elapsed(base) } else { prepared[i] };
            let accepted = socket.send(&msg);
            times[i] = (due, call, after, accepted);
        }
        thread::sleep(Duration::from_millis(1300));
        done.store(true, Ordering::Release);
        Ok(start)
    })?;
    if bounded {
        return bounds::report(
            auth, start, &slots, &times, &acks, &stamps, &received, &prepared,
        );
    }
    for segment in 0..6 {
        let mut rtt = vec![];
        let mut planned = vec![];
        let mut seen = vec![];
        let mut late = vec![];
        let mut prep = vec![];
        let mut service = vec![];
        let mut sent = 0;
        let mut sample_slot = slots[0];
        for (i, &s) in slots
            .iter()
            .enumerate()
            .filter(|(_, s)| s.segment == segment)
        {
            let (due, call, after, accepted) = times[i];
            sent += accepted as usize;
            sample_slot = s;
            late.push(call.saturating_sub(due));
            prep.push(after - call);
            service.push(after.saturating_sub(due));
            let end = acks[i].load(Ordering::Acquire);
            if accepted && end >= call && end > 0 {
                rtt.push(end - call);
                planned.push(end.saturating_sub(due));
            }
            let arrived = received[i].load(Ordering::Acquire);
            if arrived > 0 {
                seen.push(arrived);
            }
        }
        seen.sort_unstable();
        let gap = seen.windows(2).map(|z| z[1] - z[0]).max();
        let count = |v: &[u64], threshold| v.iter().filter(|&&t| t <= threshold).count();
        println!(
            "{}",
            json!({"role":if auth.who==0{"mac"}else{"win"},
    "protocol":if auth.mode==b'U'{"udp"}else{"quic"},"run":auth.run,"segment":segment,
    "hz":sample_slot.hz,"width":sample_slot.width,"bytes":50*sample_slot.width+50,
    "attempted":late.len(),"sent":sent,"received":seen.len(),"ack":rtt.len(),
    "ack8":count(&rtt,8000000),"plan_ack8":count(&planned,8000000),
    "ready1":count(&service,1000000),"wake95_ns":pct(late,95),"prep95_ns":pct(prep,95),
    "rtt50_ns":pct(rtt.clone(),50),"rtt95_ns":pct(rtt,95),
    "plan95_ns":pct(planned,95),"gap_ns":gap})
        );
    }
    Ok(())
}
fn start() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args.len() != 3 {
        return Err("usage: mac|win udp|quic|udp-clock|quic-clock|shaped|udp-capture|quic-capture run-number");
    }
    let who = match args[0].as_str() {
        "mac" => 0,
        "win" => 1,
        _ => return Err("role"),
    };
    let mode = match args[1].as_str() {
        "udp" => b'U',
        "quic" => b'Q',
        "udp-clock" => b'T',
        "quic-clock" => b'V',
        "shaped" => b'L',
        "udp-capture" => b'Y',
        "quic-capture" => b'Z',
        _ => return Err("mode"),
    };
    let run_id = args[2].parse::<u8>().map_err(|_| "run number")?;
    if mode == b'L' && !(8..=11).contains(&run_id) {
        return Err("unknown shaping schedule");
    }
    let clock = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| "clock")?
        .as_secs();
    if clock
        + (if matches!(mode, b'Q' | b'V' | b'L' | b'Z') {
            310
        } else {
            180
        })
        >= END
    {
        return Err("outside test window");
    }
    let c = config()?;
    let auth = Auth {
        key: hmac::Key::new(hmac::HMAC_SHA256, &c.key),
        run: run_id,
        mode,
        who,
    };
    let socket = socket(&c)?;
    if matches!(mode, b'Q' | b'V' | b'L' | b'Z') {
        tunnel::trial(socket, &auth)
    } else {
        run(&socket, &auth)
    }
}
fn main() {
    std::panic::set_hook(Box::new(|_| eprintln!("test invariant failed")));
    if let Err(label) = start() {
        eprintln!("stopped: {label}");
        std::process::exit(1)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fixture() {
        let slots = schedule();
        assert_eq!(slots.len(), 1756);
        assert!(slots.windows(2).all(|p| p[0].at < p[1].at));
        for s in slots {
            let mut packet = encode(s);
            assert_eq!(packet.len(), 12 + s.width * 50);
            assert!(decode(s, &packet));
            packet[12] = 0;
            assert!(!decode(s, &packet));
        }
    }
    #[test]
    fn message() {
        let auth = |mode, who, run| Auth {
            key: hmac::Key::new(hmac::HMAC_SHA256, &[7; 32]),
            mode,
            run,
            who,
        };
        let mut m = auth(b'U', 0, 1).seal(b'D', 40, &[1, 2]);
        assert_eq!(auth(b'U', 1, 1).read(&m), Some((b'D', 40, &[1, 2][..])));
        assert!(auth(b'Q', 1, 1).read(&m).is_none());
        assert!(auth(b'U', 1, 2).read(&m).is_none());
        assert!(auth(b'U', 0, 1).read(&m).is_none());
        m[5] += 1;
        assert!(auth(b'U', 1, 1).read(&m).is_none());
    }
    #[test]
    fn scope() {
        for ip in ["127.0.0.1", "0.0.0.0", "224.1.1.1", "::", "203.0.113.5"] {
            assert!(endpoint(&json!(ip), &json!(55000)).is_err())
        }
        assert!(endpoint(&json!("192.168.2.2"), &json!(80)).is_err());
    }
}
