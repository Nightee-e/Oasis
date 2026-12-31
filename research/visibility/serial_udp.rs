//! Two real UDP hops around a single paced, fixed-appointment software link.
//! All timestamps are relative. Only aggregate counts leave the process.
use super::*;
use crate::frame_udp::{self, frame_codec::Frame};
use std::sync::{atomic::AtomicU64, OnceLock};
#[path = "ingress_udp.rs"]
mod ingress_udp;
#[path = "nested_udp.rs"]
pub(crate) mod nested_udp;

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
enum Mode<'a> {
    Base,
    Tail,
    Grace(bool),
    Loss,
    Nested,
    Guard(&'a [u64], bool),
    Progress(&'a [u64], bool),
    Prune(&'a [u64], bool),
    Ordered(&'a [u64], &'a ingress_udp::Launches, bool),
}

#[derive(Clone, Copy, PartialEq)]
enum Fate {
    Unselected,
    Absent,
    LateInput,
    Gate,
    Skipped,
    Failed,
    LateCall,
    Lost,
    LateDecode,
    Timely,
}

struct Diagnosis {
    groups: [usize; 5],
    group: usize,
    first: usize,
    bins: [usize; 10],
}

fn diagnose(rows: &[Fate]) -> Diagnosis {
    use Fate::*;
    let mut d = Diagnosis {
        groups: [0; 5],
        group: 0,
        first: 0,
        bins: [0; 10],
    };
    let mut worst = HZ + 1;
    for (g, row) in rows.chunks_exact(FRAMES).enumerate() {
        let mut bins = [0usize; 10];
        let mut pass = [true; 5];
        for (j, &x) in row.iter().enumerate() {
            bins[x as usize] += 1;
            if j + 1 < HZ {
                continue;
            }
            let first = j + 1 - HZ;
            let n = bins[Timely as usize];
            if n < worst {
                worst = n;
                d.group = g;
                d.first = first;
                d.bins = bins;
            }
            let sent = n + bins[Lost as usize] + bins[LateDecode as usize];
            let gate =
                sent + bins[LateCall as usize] + bins[Skipped as usize] + bins[Failed as usize];
            let input = gate + bins[Gate as usize];
            let selected = HZ - bins[Unselected as usize];
            for (ok, count) in pass.iter_mut().zip([selected, input, gate, sent, n]) {
                *ok &= count >= 79;
            }
            bins[row[first] as usize] -= 1;
        }
        for (n, ok) in d.groups.iter_mut().zip(pass) {
            *n += usize::from(ok)
        }
    }
    d
}

struct Capture {
    fate: Vec<Fate>,
    seven: Vec<bool>,
    impact: Vec<usize>,
    stamps: Vec<u64>,
}

fn measure(
    m: &Model,
    jobs: &[Job],
    frames: &[Frame],
    packets: &[udp::Packet],
    lanes: usize,
    policy: Policy,
    mode: Mode<'_>,
) -> Capture {
    let order = match mode {
        Mode::Ordered(_, plan, _) => Some(plan),
        _ => None,
    };
    let (mode, progress, prune) = match mode {
        Mode::Ordered(limits, _, prune) => (Mode::Guard(limits, true), Some(true), prune.then_some(true)),
        Mode::Progress(limits, on) => (Mode::Guard(limits, true), Some(on), None),
        Mode::Prune(limits, on) => (Mode::Guard(limits, true), Some(true), Some(on)),
        _ => (mode, None, None),
    };
    let record_pack = progress == Some(true);
    let mut cutoff = Vec::new();
    if prune.is_some() {
        cutoff.resize(ALL, u64::MAX);
        for j in jobs {
            let slot = &mut cutoff[compact(j.id)];
            assert_eq!(*slot, u64::MAX);
            *slot = j.start;
        }
    }
    let grace = if matches!(
        mode,
        Mode::Grace(true) | Mode::Loss | Mode::Nested | Mode::Guard(..)
    ) {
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
                    assert_eq!(order.map_or_else(|| udp::lane(id, 2), |p| p.position(id) % 2), lane);
                    let i = compact(id);
                    payload[i].set(*bytes).unwrap();
                    ready[i].store(clock(), Ordering::Release);
                })
            });
            let mut failed = 0;
            let mut bytes = [0; 412];
            let mut packed = Vec::with_capacity(if record_pack { ALL / 2 } else { 0 });
            let mut work = Vec::with_capacity(if prune.is_some() { ALL / 2 } else { 0 });
            assert!(clock() < udp::tick(0) - 9 * TICK);
            for cycle in 0..FRAMES {
                for slot in (lane..K).step_by(2) {
                    let (c, g, target) = if let Some(plan) = order {
                        let (c, g, ns) = plan.lanes[lane][cycle * (K / 2) + slot / 2];
                        (c, g, ns * NS)
                    } else {
                        let nominal = cycle * 100 + usize::from(m.phase[slot]);
                        (cycle, slot, udp::tick(nominal) - 9 * TICK)
                    };
                    let raw = &frames[c * K * 8..(c + 1) * K * 8];
                    let enter = wait(target);
                    if prune == Some(true)
                        && nested_udp::progress_udp::expired(enter, cutoff[g * FRAMES + c])
                    {
                        work.push((enter, 0));
                        packed.push(0);
                        continue;
                    }
                    frame_udp::write(&mut bytes, g, 50, raw, true);
                    bytes[8..12].copy_from_slice(&(c as u32).to_le_bytes());
                    if record_pack {
                        packed.push(clock());
                    }
                    match tx.send(&bytes) {
                        Ok(n) => assert_eq!(n, bytes.len()),
                        Err(_) => failed += 1,
                    }
                    if prune.is_some() {
                        work.push((enter, clock()));
                    }
                }
            }
            done.store(true, Ordering::Release);
            let seen = reader.join().unwrap();
            (failed, seen.iter().filter(|&&x| x != 0).count(), packed, work)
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
                    calls[i] = DROP;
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

    let mut risks = 0usize;
    let (sources, sinks) = thread::scope(|s| {
        let sources = [0, 1].map(|i| s.spawn(move || source(i)));
        let sinks: Vec<_> = (0..lanes).map(|i| s.spawn(move || sink(i))).collect();
        assert!(clock() < udp::tick(0));
        let mut previous = 0;
        for (i, (job, out)) in jobs.iter().zip(&release).enumerate() {
            wait(attempt(job, previous));
            let received = ready[compact(job.id)].load(Ordering::Acquire);
            let at = clock();
            let value = if permits(job, received, at, grace) {
                if let Mode::Guard(limits, protect) = mode {
                    if nested_udp::risky(limits[i], at) {
                        risks += 1;
                        if protect {
                            out.store(DROP, Ordering::Release);
                            continue;
                        }
                    }
                }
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
    let mut fate = vec![Fate::Unselected; ALL];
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
                absent += 1;
                fate[i] = Fate::Absent;
            } else if arrival > job.start {
                late_input += 1;
                fate[i] = Fate::LateInput;
            } else {
                missed += 1;
                fate[i] = Fate::Gate;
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
        if call == 0 || call == DROP {
            assert_eq!(got, 0);
            fate[i] = if call == DROP {
                Fate::Skipped
            } else {
                Fate::Failed
            };
            continue;
        }
        assert!(call >= at && !policy.skip(call, job.due));
        sent += 1;
        fate[i] = if call > job.due {
            Fate::LateCall
        } else if got == 0 {
            Fate::Lost
        } else if got > job.due {
            Fate::LateDecode
        } else {
            Fate::Timely
        };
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
    if matches!(mode, Mode::Nested | Mode::Guard(..)) {
        assert!(policy == Policy::Skip);
        assert_eq!(
            skipped,
            fate.iter().filter(|&&v| v == Fate::Skipped).count()
        );
        let mut impact = Vec::new();
        let mut stamps = Vec::new();
        if let Mode::Guard(limits, protect) = mode {
            stamps = release.iter().map(|x| x.load(Ordering::Acquire)).collect();
            let counters = nested_udp::pressure(jobs, limits, &stamps, &fate);
            if protect {
                assert_eq!(counters[1], 0);
            }
            impact.push(risks);
            impact.extend(counters);
            if progress.is_some() {
                let ingress = prune.map(|enabled| {
                    nested_udp::progress_udp::ingress(
                        jobs, limits, &fate, enabled,
                        sources.each_ref().map(|v| (v.2.as_slice(), v.3.as_slice())),
                        order,
                    )
                });
                // Receiver absences include deliberate skips. Count only
                // genuine nonreceipts among packets actually sent.
                let cuts = ingress.map_or(0, |v| v[0] + v[1]);
                impact.extend([failed, missing - cuts]);
                impact.extend(nested_udp::progress_udp::detail(
                    jobs, limits, &fate, &ready, &stamps,
                    sources.each_ref().map(|v| v.2.as_slice()), &sinks, order,
                ));
                if let Some(extra) = ingress {
                    impact.extend(extra);
                }
            }
        }
        return Capture {
            fate,
            seven,
            impact,
            stamps,
        };
    }
    if mode == Mode::Loss {
        let d = diagnose(&fate);
        assert_eq!(d.groups[0], K);
        assert_eq!(d.groups[4], groups79);
        assert_eq!(d.bins[Fate::Timely as usize], final_floor);
        assert_eq!(d.bins.iter().sum::<usize>(), HZ);
        assert_eq!(
            fate.iter().filter(|&&v| v == Fate::Skipped).count(),
            skipped
        );
        for v in d.groups.into_iter().chain([d.group, d.first]).chain(d.bins) {
            print!("{v},")
        }
    }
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
    Capture {
        fate,
        seven,
        impact: Vec::new(),
        stamps: Vec::new(),
    }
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

pub(crate) fn tail(input: &Path, reserve: &Path, spread: &Path, experiment: &str) {
    let grace_pair = experiment == "--grace-udp";
    let loss = experiment == "--loss-udp";
    let (m, carry) = load(input);
    let alt = read_carry(spread);
    for gate in ["original", "early"] {
        let file = format!("{gate}-rotated-bounds.bin");
        assert_eq!(
            fs::read(reserve.join(&file)).unwrap(),
            fs::read(spread.join(&file)).unwrap()
        );
    }
    let plans = if loss {
        assert_eq!(alt, read_carry(reserve));
        assert_eq!(
            fs::read(reserve.join("slots.bin")).unwrap(),
            fs::read(spread.join("slots.bin")).unwrap()
        );
        [
            [0, 1].map(|p| book(reserve, p, &m, &alt, Layout::Full)),
            [0, 1].map(|p| book(spread, p, &m, &alt, Layout::Half)),
        ]
    } else {
        [
            [0, 1].map(|p| appointments(reserve, p, &m, &carry)),
            [0, 1].map(|p| book(spread, p, &m, &alt, Layout::Full)),
        ]
    };
    let packets = udp::packets();
    let frames = frames();
    let head = if loss {
        "half,prep,skip,selected79,input79,gate79,sent79,final79,w_group,w_first,w_unselected,w_absent,w_late_input,w_gate,w_skipped,w_failed,w_late_call,w_lost,w_late_decode,w_timely"
    } else if grace_pair {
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
                    let (plan, mode) = if loss {
                        (variant, Mode::Loss)
                    } else if grace_pair {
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
    fn loss_stages_and_last_window() {
        use Fate::*;
        let mut rows = vec![Timely; 5 * FRAMES];
        // Each group passes the preceding checkpoints with exactly 79/90.
        for (i, fate) in [LateInput, Gate, Skipped, LateDecode, Timely]
            .into_iter()
            .enumerate()
        {
            let end = (i + 1) * FRAMES;
            rows[end - 12..end - 1].fill(Unselected);
            rows[end - 1] = fate;
        }
        let d = diagnose(&rows);
        assert_eq!(d.groups, [5, 4, 3, 2, 1]);
        assert_eq!((d.group, d.first), (0, 270));
        assert_eq!(d.bins[Unselected as usize], 11);
        assert_eq!(d.bins[LateInput as usize], 1);
        assert_eq!(d.bins[Timely as usize], 78);
        assert_eq!(d.bins.iter().sum::<usize>(), 90);
    }

    #[test]
    fn worst_never_straddles_groups() {
        use Fate::*;
        let mut rows = vec![Timely; 2 * FRAMES];
        rows[FRAMES - 6..FRAMES + 6].fill(Absent);
        let d = diagnose(&rows);
        assert_eq!(d.groups, [2; 5]);
        assert_eq!((d.group, d.first), (0, 270));
        assert_eq!(d.bins[Timely as usize], 84);
        let all = diagnose(&vec![Timely; FRAMES]);
        assert_eq!((all.group, all.first), (0, 0));
        assert_eq!(all.bins[Timely as usize], 90);
    }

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
