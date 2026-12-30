//! Two real UDP hops around a single paced, fixed-appointment software link.
//! All timestamps are relative. Only aggregate counts leave the process.
use super::*;
use crate::frame_udp::{self, frame_codec::Frame};
use std::sync::{atomic::AtomicU64, OnceLock};

const HZ: usize = 90;
const ALL: usize = FRAMES * K;
const DROP: u64 = 1;

fn compact(id: usize) -> usize {
    let c = id % CYCLES;
    assert!(c < FRAMES);
    id / CYCLES * FRAMES + c
}

// Keep both the start eligibility and end-of-charge constraint. A descheduled
// thread cannot release a burst against old credits on resumption.
fn attempt(job: &Job, previous: u64) -> u64 {
    (job.start + WIDTH).max(previous + WIDTH)
}

fn permits(job: &Job, ready: u64, now: u64, grace: u64) -> bool {
    let paid = job.start + WIDTH;
    ready > 0 && ready <= job.start && (paid..paid + grace).contains(&now)
}

fn floor(bits: &[bool]) -> usize {
    let mut worst = HZ;
    for row in bits.chunks_exact(FRAMES) {
        let mut n = row[..HZ].iter().filter(|&&x| x).count();
        worst = worst.min(n);
        for j in HZ..FRAMES {
            n = n + usize::from(row[j]) - usize::from(row[j - HZ]);
            worst = worst.min(n);
        }
    }
    worst
}

#[derive(Clone, Copy, PartialEq)]
enum Policy {
    All,
    Count,
    Skip,
}

impl Policy {
    fn skip(self, call: u64, due: u64) -> bool {
        self == Self::Skip && call > due
    }
}

fn before_seven(at: u64, due: u64) -> bool {
    at != 0 && at <= due - 9 * TICK
}

#[derive(Clone, Copy, PartialEq)]
enum Mode {
    Base,
    Tail,
    Grace(bool),
}

fn measure(
    m: &Model,
    jobs: &[Job],
    frames: &[Frame],
    packets: &[udp::Packet],
    lanes: usize,
    policy: Policy,
    mode: Mode,
) {
    let grace = if mode == Mode::Grace(true) {
        TICK
    } else {
        WIDTH
    };
    // A write-once capture per generation avoids reusing a payload after wrap.
    let payload: Vec<OnceLock<udp::Packet>> = (0..ALL).map(|_| OnceLock::new()).collect();
    let ready: Vec<_> = (0..ALL).map(|_| AtomicU64::new(0)).collect();
    let release: Vec<_> = (0..jobs.len()).map(|_| AtomicU64::new(0)).collect();
    let base = Instant::now() + Duration::from_millis(150);
    let clock = || base.elapsed().as_nanos() as u64 * NS;
    let wait = |until| loop {
        let at = clock();
        if at >= until {
            break at;
        }
        std::hint::spin_loop();
    };

    let source = |lane: usize| {
        let done = AtomicBool::new(false);
        let (tx, rx) = udp::sockets();
        thread::scope(|s| {
            let reader = s.spawn(|| {
                udp::receive_into(rx, base, packets, &done, |id, bytes| {
                    assert_eq!(udp::lane(id, 2), lane);
                    let i = compact(id);
                    payload[i].set(*bytes).unwrap();
                    ready[i].store(clock(), Ordering::Release);
                })
            });
            let mut failed = 0;
            let mut bytes = [0; 412];
            assert!(clock() < udp::tick(0) - 9 * TICK);
            for c in 0..FRAMES {
                let raw = &frames[c * K * 8..(c + 1) * K * 8];
                for g in (lane..K).step_by(2) {
                    let nominal = c * 100 + usize::from(m.phase[g]);
                    wait(udp::tick(nominal) - 9 * TICK);
                    frame_udp::write(&mut bytes, g, 50, raw, true);
                    bytes[8..12].copy_from_slice(&(c as u32).to_le_bytes());
                    match tx.send(&bytes) {
                        Ok(n) => assert_eq!(n, bytes.len()),
                        Err(_) => failed += 1,
                    }
                }
            }
            done.store(true, Ordering::Release);
            let seen = reader.join().unwrap();
            (failed, seen.iter().filter(|&&x| x != 0).count())
        })
    };

    // Socket workers cannot publish to the receiver before the shared link
    // has charged the packet. Their actual send calls can be later or bunched.
    let sink = |lane: usize| {
        let done = AtomicBool::new(false);
        let (tx, rx) = udp::sockets();
        thread::scope(|s| {
            let reader = s.spawn(|| udp::receive(rx, base, packets, &done));
            let mut calls = vec![0; ALL];
            let mut expired = 0usize;
            assert!(clock() < udp::tick(0));
            for (job, at) in jobs.iter().zip(&release) {
                if udp::lane(job.id, lanes) != lane {
                    continue;
                }
                let stamp = loop {
                    let v = at.load(Ordering::Acquire);
                    if v != 0 {
                        break v;
                    }
                    assert!(base.elapsed() < Duration::from_secs(30));
                    std::hint::spin_loop();
                };
                if stamp == DROP {
                    continue;
                }
                let i = compact(job.id);
                let bytes = payload[i].get().unwrap();
                let call = clock();
                assert!(call >= stamp);
                expired += usize::from(call > job.due);
                if policy.skip(call, job.due) {
                    continue;
                }
                if let Ok(n) = tx.send(bytes) {
                    assert_eq!(n, bytes.len());
                    calls[i] = call;
                }
            }
            done.store(true, Ordering::Release);
            (calls, reader.join().unwrap(), expired)
        })
    };

    let (sources, sinks) = thread::scope(|s| {
        let sources = [0, 1].map(|i| s.spawn(move || source(i)));
        let sinks: Vec<_> = (0..lanes).map(|i| s.spawn(move || sink(i))).collect();
        assert!(clock() < udp::tick(0));
        let mut previous = 0;
        for (job, out) in jobs.iter().zip(&release) {
            wait(attempt(job, previous));
            let received = ready[compact(job.id)].load(Ordering::Acquire);
            let at = clock();
            let value = if permits(job, received, at, grace) {
                previous = at;
                at
            } else {
                DROP
            };
            out.store(value, Ordering::Release);
        }
        (
            sources.map(|h| h.join().unwrap()),
            sinks
                .into_iter()
                .map(|h| h.join().unwrap())
                .collect::<Vec<_>>(),
        )
    });

    let failed: usize = sources.iter().map(|v| v.0).sum();
    let received: usize = sources.iter().map(|v| v.1).sum();
    let missing = ALL - failed - received;
    let (mut absent, mut late_input, mut missed, mut sent, mut lost, mut late) = (0, 0, 0, 0, 0, 0);
    let (mut prior, mut tight, mut overdue, mut slack500) = (0, 0, 0, 0);
    let mut admitted = vec![false; ALL];
    let mut timely = vec![false; ALL];
    let mut seven = vec![false; ALL];
    let (mut delayed, mut delayed7, mut delayed8) = (0, 0, 0);
    for (job, out) in jobs.iter().zip(&release) {
        let i = compact(job.id);
        let arrival = ready[i].load(Ordering::Acquire);
        let at = out.load(Ordering::Acquire);
        let (calls, seen, _) = &sinks[udp::lane(job.id, lanes)];
        let call = calls[i];
        let got = seen[job.id];
        assert_ne!(at, 0);
        if arrival != 0 {
            assert!(arrival >= job.due - 72 * TICK);
            overdue += usize::from(arrival > job.ready);
        }
        if at == DROP {
            assert_eq!((call, got), (0, 0));
            if arrival == 0 {
                absent += 1
            } else if arrival > job.start {
                late_input += 1
            } else {
                missed += 1
            }
            continue;
        }
        assert!(permits(job, arrival, at, grace) && at >= prior + WIDTH);
        if at >= job.start + 2 * WIDTH {
            delayed += 1;
            delayed7 += usize::from(before_seven(got, job.due));
            delayed8 += usize::from(got > 0 && got <= job.due);
        }
        prior = at;
        admitted[i] = true;
        if call == 0 {
            assert_eq!(got, 0);
            continue;
        }
        assert!(call >= at && !policy.skip(call, job.due));
        sent += 1;
        tight += usize::from(call < job.start + 2 * WIDTH);
        if got == 0 {
            lost += 1;
            continue;
        }
        assert!(got >= call);
        if got > job.due {
            late += 1;
            continue;
        }
        timely[i] = true;
        seven[i] = before_seven(got, job.due);
        slack500 += usize::from(got + 500_000 * NS <= job.due);
    }
    let (passed, _, _) = quality(&admitted);
    let (count, min, run) = quality(&timely);
    let gate_floor = floor(&admitted);
    let final_floor = floor(&timely);
    let groups79 = timely
        .chunks_exact(FRAMES)
        .filter(|row| floor(row) >= 79)
        .count();
    assert_eq!(jobs.len(), absent + late_input + missed + passed);
    assert_eq!(sent, lost + late + count);
    let expired: usize = sinks.iter().map(|v| v.2).sum();
    let skipped = if policy == Policy::Skip { expired } else { 0 };
    let out_failed = passed - sent - skipped;
    if let Mode::Grace(wide) = mode {
        assert!(wide || delayed == 0);
        print!("{delayed},{delayed7},{delayed8},");
    }
    if mode != Mode::Base {
        let (n, low, run7) = quality(&seven);
        let floor7 = floor(&seven);
        let groups7 = seven
            .chunks_exact(FRAMES)
            .filter(|row| floor(row) >= 79)
            .count();
        assert!(
            n <= slack500
                && low <= min
                && run7 >= run
                && floor7 <= final_floor
                && groups7 <= groups79
        );
        print!("{n},{low},{run7},{floor7},{groups7},");
    }
    if policy != Policy::All {
        assert!(expired <= skipped + lost + late + out_failed);
        print!("{expired},{skipped},");
    }
    println!("{lanes},{},{failed},{missing},{absent},{overdue},{late_input},{missed},{passed},{gate_floor},{out_failed},{tight},{lost},{late},{count},{min},{run},{final_floor},{groups79},{slack500}",jobs.len());
}

fn frames() -> Vec<Frame> {
    (0..ALL * 8)
        .map(|i| {
            let round = i / (HZ * K * 8);
            let mut f = frame_udp::sample(i % (HZ * K * 8), HZ);
            f.seq += (round * HZ) as u64;
            f.micros += round as u64 * 1_000_000;
            f
        })
        .collect()
}

const FIELDS:&str="lanes,selected,source_failed,source_missing,absent,beyond_bound,late_input,missed_gate,passed,gate_floor,out_failed,tight,lost,late,in_time,min,run,floor,groups79,slack500";

pub(crate) fn run(input: &Path, stable: &Path, reserve: &Path) {
    let (m, carry) = load(input);
    let plans = [stable, reserve].map(|dir| [0, 1].map(|p| appointments(dir, p, &m, &carry)));
    let packets = udp::packets();
    let frames = frames();
    println!("trial,reserve,prep,{FIELDS}");
    for trial in 0..4 {
        for a in 0..2 {
            let variant = (a + trial) % 2;
            for b in 0..2 {
                let prep = (b + trial / 2) % 2;
                let first = (trial + trial / 2 + variant + prep) % 2;
                for lanes in [1 + first, 2 - first] {
                    print!("{trial},{variant},{prep},");
                    measure(
                        &m,
                        &plans[variant][prep],
                        &frames,
                        &packets,
                        lanes,
                        Policy::All,
                        Mode::Base,
                    );
                }
            }
        }
    }
}

pub(crate) fn expiry(input: &Path, reserve: &Path) {
    let (m, carry) = load(input);
    let jobs = appointments(reserve, 1, &m, &carry);
    let packets = udp::packets();
    let frames = frames();
    println!("trial,skip,expired,skipped,{FIELDS}");
    for trial in 0..8 {
        let first = trial % 2;
        for lanes in [1 + first, 2 - first] {
            let order = (trial / 2 + lanes) % 2;
            for skip in [order, 1 - order] {
                print!("{trial},{skip},");
                let policy = if skip == 1 {
                    Policy::Skip
                } else {
                    Policy::Count
                };
                measure(&m, &jobs, &frames, &packets, lanes, policy, Mode::Base);
            }
        }
    }
}

pub(crate) fn tail(input: &Path, reserve: &Path, spread: &Path, grace_pair: bool) {
    let (m, carry) = load(input);
    let alt = read_carry(spread);
    for gate in ["original", "early"] {
        let file = format!("{gate}-rotated-bounds.bin");
        assert_eq!(
            fs::read(reserve.join(&file)).unwrap(),
            fs::read(spread.join(&file)).unwrap()
        );
    }
    let plans = [
        [0, 1].map(|p| appointments(reserve, p, &m, &carry)),
        [0, 1].map(|p| book(spread, p, &m, &alt, true)),
    ];
    let packets = udp::packets();
    let frames = frames();
    let head = if grace_pair {
        "wide,prep,skip,delayed,delayed7,delayed8"
    } else {
        "spread,prep,skip"
    };
    println!("trial,{head},seven,min7,run7,floor7,groups7,expired,skipped,{FIELDS}");
    for trial in 0..4 {
        for a in 0..2 {
            let prep = (trial + a) % 2;
            for b in 0..2 {
                let skip = (trial / 2 + b) % 2;
                let policy = if skip == 1 {
                    Policy::Skip
                } else {
                    Policy::Count
                };
                let first = (trial + trial / 2 + prep + skip) % 2;
                for variant in [first, 1 - first] {
                    print!("{trial},{variant},{prep},{skip},");
                    let (plan, mode) = if grace_pair {
                        (1, Mode::Grace(variant == 1))
                    } else {
                        (variant, Mode::Tail)
                    };
                    measure(&m, &plans[plan][prep], &frames, &packets, 2, policy, mode);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn release_grace_preserves_payment_and_ready_time() {
        let x = 50 * WIDTH;
        let j = Job {
            id: 0,
            gate: x,
            ready: x,
            start: x,
            due: x + 9 * TICK + WIDTH,
        };
        assert!(!permits(&j, x, x + 2 * WIDTH, WIDTH));
        assert!(permits(&j, x, x + 2 * WIDTH, TICK));
        assert!(!permits(&j, x + 1, x + 2 * WIDTH, TICK));
        assert!(!permits(&j, x, x + WIDTH - 1, TICK));
        assert!(permits(&j, x, x + WIDTH + TICK - 1, TICK));
        assert!(!permits(&j, x, x + WIDTH + TICK, TICK));
    }

    #[test]
    fn one_ms_left_counts_equality_but_not_absence() {
        let due = 72 * TICK;
        assert_eq!(9 * TICK, 1_000_000 * NS);
        assert!(before_seven(63 * TICK, due));
        assert!(!before_seven(63 * TICK + 1, due));
        assert!(!before_seven(0, due));
        assert!(!Policy::Skip.skip(63 * TICK + 1, due));
    }

    #[test]
    fn expiry_never_cancels_a_timely_packet() {
        for call in [99, 100, 101] {
            assert!(!Policy::All.skip(call, 100));
            assert!(!Policy::Count.skip(call, 100));
            assert_eq!(Policy::Skip.skip(call, 100), call == 101);
        }
    }

    #[test]
    fn real_spacing_not_just_slot_order() {
        let x = 10 * WIDTH;
        let j = Job {
            id: 0,
            gate: x,
            ready: x,
            start: x,
            due: x + 3 * WIDTH,
        };
        assert_eq!(attempt(&j, 0), x + WIDTH);
        assert_eq!(attempt(&j, x + 1), x + WIDTH + 1);
        assert!(permits(&j, x, x + WIDTH, WIDTH));
        assert!(!permits(&j, 0, x + WIDTH, WIDTH));
        assert!(!permits(&j, x + 1, x + WIDTH, WIDTH));
        assert!(!permits(&j, x, x + WIDTH - 1, WIDTH));
        assert!(permits(&j, x, x + 2 * WIDTH - 1, WIDTH));
        assert!(!permits(&j, x, x + 2 * WIDTH, WIDTH));
    }

    #[test]
    fn full_window_including_cold_edges() {
        let mut row = vec![false; FRAMES];
        assert_eq!(floor(&row), 0);
        row[1..FRAMES - 1].fill(true);
        assert_eq!(floor(&row), 89);
        row[100..120].fill(false);
        assert_eq!(floor(&row), 70);
        row[FRAMES - 91..].fill(false);
        assert_eq!(floor(&row), 0);
    }
}
