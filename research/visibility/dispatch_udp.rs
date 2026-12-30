//! Replay only the exit, with real clock pacing and a connected loopback pair.
//! Always attempt the full selection. Two serialization ledgers are counterfactual.
use super::*;
use std::{io::ErrorKind, net::UdpSocket, sync::OnceLock, time::Duration};

pub(super) const HEADER:&str="selected,failed,missing,late_decode,in_time,call_fit,return_fit,both,empty,miss_run,min,decode_gap_ns";
type Packet = [u8; 412];

pub(super) fn packets() -> Vec<Packet> {
    // Repeat the motion path once a second, with distinct IDs and sample times.
    let mut frames: Vec<_> = (0..K * 8).map(|i| frame_udp::sample(i, HZ)).collect();
    let mut packets = vec![[0; 412]; JOBS];
    for cycle in 0..CYCLES {
        for (i, f) in frames.iter_mut().enumerate() {
            *f = frame_udp::sample(cycle % HZ * K * 8 + i, HZ);
            f.seq += (cycle / HZ * HZ) as u64;
            f.micros += (cycle / HZ) as u64 * 1_000_000;
        }
        for g in 0..K {
            let p = &mut packets[g * CYCLES + cycle];
            frame_udp::write(p, g, 50, &frames, true);
            p[8..12].copy_from_slice(&(cycle as u32).to_le_bytes());
        }
    }
    packets
}

fn finish(prev: u64, ready: u64, bytes: u16) -> u64 {
    prev.max(ready) + u64::from(bytes) * BYTE
}

fn tick(t: usize) -> u64 {
    (100 + t as u64) * TICK
}
fn deadline(t: usize, age: u8) -> u64 {
    tick(t) + (73 - u64::from(age)) * TICK
}

fn receive(rx: UdpSocket, base: Instant, packets: &[Packet]) -> Vec<u64> {
    let mut seen = vec![0; JOBS];
    let mut buf = [0; 1200];
    while base.elapsed() < Duration::from_millis(8300) {
        let n = match rx.recv(&mut buf) {
            Ok(n) => n,
            Err(e) if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) => continue,
            Err(e) => panic!("{e}"),
        };
        let (i, frames) = frame_udp::read(&buf[..n], CYCLES, 50, true).unwrap();
        std::hint::black_box(&frames);
        let at = base.elapsed().as_nanos() as u64 * NS;
        let (cycle, g) = (i / K, i % K);
        let id = g * CYCLES + cycle;
        assert_eq!(packets[id], &buf[..n]);
        assert_eq!(seen[id], 0);
        for (j, f) in frames.iter().enumerate() {
            let slot = (g * 8 + j) as u64;
            assert_eq!(f.seq, (slot << 32) + cycle as u64);
            assert_eq!(
                f.micros,
                (1 << 54) + slot * 100_000_000 + cycle as u64 * 1_000_000 / HZ as u64
            );
        }
        seen[id] = at;
    }
    seen
}

pub(super) fn play(input: &Input, guard: bool, prep: u64, carry: &[u64], packets: &[Packet]) {
    let (mut q, at) = settle(input, guard);
    let old = q.clone();
    let tx = UdpSocket::bind("127.0.0.1:0").unwrap();
    let rx = UdpSocket::bind("127.0.0.1:0").unwrap();
    tx.connect(rx.local_addr().unwrap()).unwrap();
    rx.connect(tx.local_addr().unwrap()).unwrap();
    rx.set_read_timeout(Some(Duration::from_millis(20)))
        .unwrap();

    // Single-use cells avoid a blocking wakeup on every gate. No queue decisions
    // or sockets are shared between trials.
    let cells: Vec<OnceLock<Vec<Command>>> = (0..S).map(|_| OnceLock::new()).collect();
    let buffers: Vec<_> = (0..S).map(|_| Vec::with_capacity(32)).collect();
    let mut calls = vec![[0u64; 2]; JOBS];
    let base = Instant::now() + Duration::from_millis(50);
    let clock = || base.elapsed().as_nanos() as u64 * NS;
    let wait = |until: u64| {
        while clock() < until {
            std::hint::spin_loop()
        }
    };
    let seen = thread::scope(|scope| {
        let reader = scope.spawn(|| receive(rx, base, packets));
        scope.spawn(|| {
            let mut scratch = [Vec::with_capacity(64), Vec::with_capacity(64)];
            for (t, mut out) in buffers.into_iter().enumerate() {
                wait(tick(t) - prep * TICK);
                q.decide(input, at + t as u64, &mut scratch, &mut out);
                assert!(cells[t].set(out).is_ok());
            }
        });
        for (t, cell) in cells.iter().enumerate() {
            wait(tick(t) + carry[t % TICKS] * BYTE);
            let batch = loop {
                if let Some(v) = cell.get() {
                    break v;
                }
                assert!(
                    base.elapsed() < Duration::from_millis(8200),
                    "producer stopped"
                );
                std::hint::spin_loop();
            };
            for cmd in batch {
                let pair = &mut calls[cmd.id];
                let packet = &packets[cmd.id];
                pair[0] = clock();
                if let Ok(n) = tx.send(packet) {
                    pair[1] = clock();
                    assert_eq!(n, packet.len());
                }
            }
        }
        assert!(base.elapsed() < Duration::from_millis(8200));
        reader.join().unwrap()
    });
    assert!(old.same(&q));
    let (mut selected, mut failed, mut missing, mut late) = (0, 0, 0, 0);
    let (mut call_fit, mut return_fit, mut both) = (0, 0, 0);
    let mut timely = vec![false; JOBS];
    let mut prev = vec![0; K];
    let mut gap = 0;
    for (t, cell) in cells.iter().enumerate() {
        let start = tick(t) + carry[t % TICKS] * BYTE;
        let end = start + input.slots[t % TICKS] as u64 * FEE as u64 * BYTE;
        let (mut a, mut b) = (start, start);
        for cmd in cell.get().unwrap() {
            let [call, ret] = calls[cmd.id];
            let receipt = seen[cmd.id];
            assert!(call >= start);
            selected += 1;
            if ret == 0 {
                assert_eq!(receipt, 0);
                failed += 1;
                a = end;
                b = end;
                continue;
            }
            assert!(ret >= call);
            a = finish(a, call, cmd.bytes);
            b = finish(b, ret, cmd.bytes);
            call_fit += usize::from(a <= end);
            return_fit += usize::from(b <= end);
            if receipt == 0 {
                missing += 1;
                continue;
            }
            assert!(receipt >= call);
            if receipt > deadline(t, cmd.age) {
                late += 1;
                continue;
            }
            both += usize::from(b <= end);
            assert!(!timely[cmd.id]);
            timely[cmd.id] = true;
            let last = &mut prev[cmd.id / CYCLES];
            if *last != 0 {
                gap = gap.max(receipt - *last)
            }
            *last = receipt;
        }
    }
    let count = timely.iter().filter(|&&ok| ok).count();
    assert_eq!(count + failed + missing + late, selected);
    assert!(both <= count && both <= return_fit && return_fit <= call_fit && call_fit <= selected);
    let mut empty = 0;
    let mut min = CYCLES;
    let mut run = 0;
    for group in timely.chunks_exact(CYCLES) {
        let n = group.iter().filter(|&&ok| ok).count();
        min = min.min(n);
        empty += usize::from(n == 0);
        // Finite sequence by source generation. Never extrapolate across trials.
        run = run.max(group.split(|ok| *ok).map(|s| s.len()).max().unwrap());
    }
    println!("{selected},{failed},{missing},{late},{count},{call_fit},{return_fit},{both},{empty},{run},{min},{}",gap/NS);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cpu_and_socket_wait_share_the_slot() {
        let end = 1000 * BYTE;
        assert_eq!(finish(0, 100 * BYTE, 600), 700 * BYTE);
        assert_eq!(finish(700 * BYTE, 650 * BYTE, 300), end);
        assert!(finish(700 * BYTE, 700 * BYTE + 1, 300) > end);
    }

    #[test]
    fn last_tick_and_previous_cycle() {
        assert_eq!(deadline(0, 72), 101 * TICK);
        assert_eq!(deadline(S - 1, 10), (100 + S as u64 + 62) * TICK);
    }
}
