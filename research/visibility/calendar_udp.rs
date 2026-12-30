//! Fixed appointments. Pre-encoded frames become available only at the
//! specified worst ingress time. UDP measures host work, not NIC launch time.
use super::{
    fs, thread, udp, Instant, Model, Ordering, Path, BYTE, CYCLES, FEE, JOBS, K, NS, TICK, TICKS,
};
use std::{sync::atomic::AtomicBool, time::Duration};
use udp::tick;
#[path = "serial_udp.rs"]
pub(crate) mod serial_udp;
#[path = "shared_calendar.rs"]
mod shared_calendar;

const WIDTH: u64 = FEE as u64 * BYTE;
const SECONDS: usize = 4;
const FRAMES: usize = 90 * SECONDS;

struct Job {
    id: usize,
    gate: u64,
    ready: u64,
    start: u64,
    due: u64,
}

fn job(n: usize, carry: u64, g: usize, t: usize, prep: u64, lag: u8, k: u8) -> Job {
    assert!(n + lag as usize <= t && t < n + 63);
    let gate = tick(t);
    let start = gate + (carry + u64::from(k) * FEE as u64) * BYTE;
    assert!(start + WIDTH <= gate + TICK);
    Job {
        id: g * CYCLES + n / 100,
        gate,
        ready: tick(n + lag as usize) - prep * TICK,
        start,
        due: tick(n) + 63 * TICK,
    }
}

impl Job {
    fn target(&self, lead: bool) -> u64 {
        if lead {
            self.ready.max(self.start - TICK)
        } else {
            self.gate
        }
    }
    // Counterfactual: return is the enqueue time into a timed egress device.
    fn accepts(&self, ret: u64, tail: u64) -> bool {
        ret <= self.start && self.start + WIDTH + tail <= self.due
    }
}

fn appointments(path: &Path, prep: u64, m: &Model, carry: &[u64]) -> Vec<Job> {
    book(path, prep, m, carry, Layout::Fixed)
}

fn covers_645(slots: &[u8]) -> bool {
    (0..TICKS).all(|t| {
        (0..63)
            .map(|d| usize::from(slots[(t + d) % TICKS]))
            .sum::<usize>()
            >= 645
    })
}

#[derive(Clone, Copy, PartialEq)]
enum Layout {
    Fixed,
    Full,
    Half,
}

fn book(path: &Path, prep: u64, m: &Model, carry: &[u64], layout: Layout) -> Vec<Job> {
    let name = if prep == 0 { "original" } else { "early" };
    let load = |name: &str| fs::read(path.join(name)).unwrap();
    let table = load(&format!("{name}-rotated.bin"));
    let delay = load(&format!("{name}-rotated-bounds.bin"));
    let phase = load("phases.bin");
    let slots = load("slots.bin");
    assert!(m
        .phase
        .iter()
        .copied()
        .eq(phase.iter().copied().map(u16::from)));
    let cal = shared_calendar::Calendar::new(&table, &phase, &slots, &delay).unwrap();
    if layout != Layout::Fixed {
        assert!(covers_645(&slots));
        assert_eq!(carry.len(), TICKS);
        assert!(carry
            .iter()
            .zip(&slots)
            .all(|(&c, &n)| c <= 319 && c + u64::from(n) * FEE as u64 <= 13888));
    } else {
        assert!(m.slots[1]
            .iter()
            .copied()
            .eq(slots.iter().copied().map(u16::from)));
    }
    let mut jobs = Vec::new();
    let mut used = vec![false; JOBS];
    // Cold start: address by nominal generation. Include the final service
    // tail exactly once. A job never wraps to a future cycle's payload.
    for t in 0..SECONDS * TICKS + 62 {
        for k in 0..slots[t % TICKS] {
            let Some(s) = cal.get(t as u64, k) else {
                continue;
            };
            let n = s.nominal as usize;
            if n >= SECONDS * TICKS {
                continue;
            }
            let g = s.group as usize;
            let j = job(
                n,
                carry[t % TICKS],
                g,
                t,
                prep,
                delay[n / 100 % 90 * K + g],
                k,
            );
            assert!(!used[j.id]);
            used[j.id] = true;
            jobs.push(j);
        }
    }
    let (expected, tail) = match layout {
        Layout::Fixed => ([105955, 104998], 0),
        Layout::Full => ([107430, 106932], 9 * TICK),
        Layout::Half => ([109496, 109194], 9 * TICK / 2),
    };
    assert_eq!(jobs.len(), SECONDS * expected[prep as usize]);
    assert!(jobs.iter().all(|j| j.start + WIDTH + tail <= j.due));
    assert!(jobs
        .windows(2)
        .all(|pair| pair[0].start + WIDTH <= pair[1].start));
    jobs
}

fn measure(jobs: &[Job], packets: &[udp::Packet], lanes: usize, lead: bool) {
    let base = Instant::now() + Duration::from_millis(100);
    let clock = || base.elapsed().as_nanos() as u64 * NS;
    let pair = |lane| {
        let done = AtomicBool::new(false);
        thread::scope(|scope| {
            let (tx, rx) = udp::sockets();
            let reader = scope.spawn(|| udp::receive(rx, base, packets, &done));
            let mut times = vec![[0u64; 2]; JOBS];
            assert!(clock() < tick(0) - TICK);
            for j in jobs {
                if udp::lane(j.id, lanes) != lane {
                    continue;
                }
                let packet = &packets[j.id];
                let stamp = &mut times[j.id];
                let target = j.target(lead);
                while clock() < target {
                    std::hint::spin_loop()
                }
                stamp[0] = clock();
                if let Ok(n) = tx.send(packet) {
                    stamp[1] = clock();
                    assert_eq!(n, packet.len());
                }
            }
            done.store(true, Ordering::Release);
            (times, reader.join().unwrap())
        })
    };
    let traces = thread::scope(|scope| {
        let other = (lanes == 2).then(|| scope.spawn(|| pair(1)));
        let mut result = vec![pair(0)];
        if let Some(h) = other {
            result.push(h.join().unwrap())
        }
        result
    });

    let (mut failed, mut missing, mut late) = (0, 0, 0);
    let (mut call_ready, mut ret_ready, mut both, mut before) = (0, 0, 0, 0);
    let (mut full, mut plus50) = (0, 0);
    let mut actual = vec![false; K * FRAMES];
    let mut priced = actual.clone();
    for j in jobs {
        let (times, seen) = &traces[udp::lane(j.id, lanes)];
        let [call, ret] = times[j.id];
        let got = seen[j.id];
        assert!(call >= j.target(lead) && call >= j.ready);
        if ret == 0 {
            failed += 1;
            assert_eq!(got, 0);
            continue;
        }
        assert!(ret >= call);
        call_ready += usize::from(call <= j.start);
        ret_ready += usize::from(ret <= j.start);
        if got == 0 {
            missing += 1;
            continue;
        }
        assert!(got >= call);
        before += usize::from(got < j.start);
        if got > j.due {
            late += 1;
            continue;
        }
        let i = j.id / CYCLES * FRAMES + j.id % CYCLES;
        actual[i] = true;
        both += usize::from(ret <= j.start);
        let tail = got.saturating_sub(ret);
        priced[i] = j.accepts(ret, tail);
        full += usize::from(j.accepts(ret, got - call));
        plus50 += usize::from(j.accepts(ret, tail + 50_000 * NS));
    }
    let (count, min, run) = quality(&actual);
    let (paid, pmin, prun) = quality(&priced);
    assert_eq!(count + late + missing + failed, jobs.len());
    assert!(paid <= both && full <= paid && plus50 <= paid);
    println!("{lanes},{},{failed},{missing},{late},{count},{min},{run},{call_ready},{ret_ready},{both},{before},{paid},{pmin},{prun},{full},{plus50}",jobs.len());
}

// All nominal generations, including non-admissions and both cold edges.
fn quality(bits: &[bool]) -> (usize, usize, usize) {
    let (mut total, mut min, mut run) = (0, FRAMES, 0);
    for row in bits.chunks_exact(FRAMES) {
        let n = row.iter().filter(|&&v| v).count();
        total += n;
        min = min.min(n);
        run = run.max(row.split(|v| *v).map(|r| r.len()).max().unwrap_or(0));
    }
    (total, min, run)
}

fn read_carry(input: &Path) -> Vec<u64> {
    fs::read_to_string(input.join("carry.txt"))
        .unwrap()
        .split_whitespace()
        .map(|x| x.parse().unwrap())
        .collect()
}

fn load(input: &Path) -> (Model, Vec<u64>) {
    let m = Model::load(input);
    let carry = read_carry(input);
    assert_eq!(carry.len(), TICKS);
    assert!(carry
        .iter()
        .zip(&m.slots[1])
        .all(|(&c, &n)| c + u64::from(n) * FEE as u64 <= 13888));
    (m, carry)
}

pub(crate) fn run(input: &Path, stable: &Path) {
    let (m, carry) = load(input);
    let plans = [0, 1].map(|p| appointments(stable, p, &m, &carry));
    let packets = udp::packets();
    println!("trial,prep,lead,lanes,selected,failed,missing,late,in_time,min,run,call_ready,ret_ready,both,before,priced,priced_min,priced_run,full,plus50");
    for trial in 0..4 {
        for gate in 0..2 {
            let prep = (trial + gate) % 2;
            for mode in 0..2 {
                let lead = (trial / 2 + mode) % 2;
                let order = if (trial + trial / 2 + prep + lead) % 2 == 0 {
                    [1, 2]
                } else {
                    [2, 1]
                };
                for lanes in order {
                    print!("{trial},{prep},{lead},");
                    measure(&plans[prep], &packets, lanes, lead == 1)
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn spread_checks_the_cyclic_minimum() {
        let mut slots = vec![11; TICKS];
        slots[TICKS - 32..].fill(10);
        slots[..16].fill(10);
        assert!(covers_645(&slots));
        slots[16] = 10;
        assert!(!covers_645(&slots));
    }

    #[test]
    fn gate_or_lead_respects_worst_release() {
        let j = job(11, 3, 5, 12, 0, 1, 2);
        assert_eq!(j.id, 5 * CYCLES);
        assert_eq!(j.target(false), tick(12));
        assert_eq!(j.target(true), tick(12)); // original gate, lag=1
        assert_eq!(j.start, tick(12) + (3 + 2 * 596) * BYTE);
        assert_eq!(j.due, tick(11) + 63 * TICK);
        let e = job(11, 3, 5, 12, 1, 1, 2);
        assert_eq!(e.target(true), e.start - TICK);
        assert_eq!(e.target(false), tick(12));
    }

    #[test]
    fn last_batch_does_not_borrow_future_budget() {
        let j = job(0, 0, 0, 62, 0, 62, 0);
        assert_eq!(j.target(true), j.start);
        assert_eq!(j.due - j.start, TICK);
        assert!(j.accepts(j.start, j.due - j.start - WIDTH));
        assert!(!j.accepts(j.start + 1, 0));
        assert!(!j.accepts(j.start, j.due - j.start - WIDTH + 1));
    }

    #[test]
    #[should_panic]
    fn ineligible_arrival() {
        job(1, 0, 0, 5, 0, 5, 1);
    }
}
