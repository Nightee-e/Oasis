//! Measure one queue decision per tick. Frozen decisions are priced again
//! with serial CPU debt. Late transmission never borrows another reservation.
use super::{fair_port::Repair, *};
use std::time::Instant;

#[path = "dispatch_udp.rs"]
mod udp;
#[path = "calendar_udp.rs"]
pub(super) mod calendar_udp;

// Scale by 9 * 13888 to avoid rounding either the 1/9000 s gate or the link.
const BYTE: u64 = 1_000_000;
const TICK: u64 = 13888 * BYTE;
const NS: u64 = 13888 * 9;

fn available(carry: u64, grant: u64, finish: u64, prep: u64) -> u64 {
    (grant * BYTE).saturating_sub(finish.saturating_sub(prep * TICK + carry * BYTE)) / BYTE
}

// Starting from zero gives the largest positive suffix sum. Repeating the
// trace cannot increase it if the sum of a complete cycle is nonpositive.
fn cycle_debt(work: &[u64], tick: u64) -> u64 {
    assert!(work.iter().sum::<u64>() <= work.len() as u64 * tick);
    work.iter().fold(0u64, |d, w| (d + w).saturating_sub(tick))
}

#[derive(Clone)]
enum Queue {
    Edf(Port),
    Guard(Repair),
}

#[derive(Clone, Copy)]
struct Command {
    id: usize,
    age: u8,
    bytes: u16,
}

struct Input<'a> {
    gates: &'a Gates,
    slots: &'a [u16],
    fees: &'a [u16],
}

impl Queue {
    fn same(&self, other: &Self) -> bool {
        match (self, other) {
            (Self::Edf(a), Self::Edf(b)) => a.same_state(b),
            (Self::Guard(a), Self::Guard(b)) => a.same_state(b),
            _ => false,
        }
    }

    fn decide(
        &mut self,
        input: &Input,
        now: u64,
        scratch: &mut [Vec<Arrival>; 2],
        out: &mut Vec<Command>,
    ) {
        out.clear();
        let local = now as usize % TICKS;
        let grant = input.slots[local] * FEE as u16;
        let price = |stamp: u64, g: usize| input.fees[stamp as usize / 100 % 144 * K + g];
        let incoming = input.gates.at[local].iter().filter_map(|r| {
            let nominal = now.checked_sub(r.lag as u64)?;
            Some(Arrival {
                nominal,
                rank: r.rank,
                bytes: price(nominal, r.group as usize),
            })
        });
        let mut emit = |stamp: u64, rank: u8| {
            let g = input.gates.first[stamp as usize % 100] + rank as usize;
            let id = g * CYCLES + stamp as usize / 100 % CYCLES;
            out.push(Command {
                id,
                age: 10 + (now - stamp) as u8,
                bytes: price(stamp, g),
            });
        };
        match self {
            Self::Edf(p) => {
                let step = p.step(grant, incoming, |stamp, rank, _, done| {
                    assert!(done);
                    emit(stamp, rank)
                });
                assert_eq!(step.rejected, 0);
            }
            Self::Guard(q) => q.step(grant, Some((input.slots, 60)), incoming, scratch, emit),
        }
    }
}

fn settle(input: &Input, guard: bool) -> (Queue, u64) {
    let mut q = if guard {
        Queue::Guard(Repair::new())
    } else {
        Queue::Edf(Port::new(Policy::Whole))
    };
    let mut scratch = [vec![], vec![]];
    let mut out = Vec::with_capacity(32);
    for pass in 0..8 {
        let old = q.clone();
        for t in pass * S..(pass + 1) * S {
            q.decide(input, t as u64, &mut scratch, &mut out)
        }
        if pass > 0 && q.same(&old) {
            return (q, ((pass + 1) * S) as u64);
        }
    }
    panic!("queue did not close")
}

fn measure(input: &Input, guard: bool, prep: u64, carry: &[u64]) {
    let (mut q, at) = settle(input, guard);
    let old = q.clone();
    let mut scratch = [Vec::with_capacity(64), Vec::with_capacity(64)];
    let mut out = Vec::with_capacity(32);
    let mut cmds = Vec::with_capacity(JOBS);
    let mut ends = Vec::with_capacity(S);
    let mut work = Vec::with_capacity(S);
    for t in 0..S {
        let start = Instant::now();
        q.decide(input, at + t as u64, &mut scratch, &mut out);
        std::hint::black_box(&out);
        work.push(start.elapsed().as_nanos() as u64 * NS);
        cmds.extend_from_slice(&out);
        ends.push(cmds.len());
    }
    assert!(old.same(&q));
    let initial = cycle_debt(&work, TICK);
    let mut debt = initial;
    let mut ideal = vec![0; JOBS];
    let mut paid = vec![0; JOBS];
    let (mut first, mut busy, mut delayed, mut cut) = (0, 0, 0, 0);
    for t in 0..S {
        let grant = input.slots[t % TICKS] as u64 * FEE as u64;
        let mut room = available(carry[t % TICKS], grant, debt + work[t], prep);
        debt = (debt + work[t]).saturating_sub(TICK);
        let batch = &cmds[first..ends[t]];
        if !batch.is_empty() {
            busy += 1;
            delayed += usize::from(room < grant);
        }
        let mut blocked = false;
        for cmd in batch {
            assert_eq!(ideal[cmd.id], 0);
            ideal[cmd.id] = cmd.age;
            blocked |= room < u64::from(cmd.bytes);
            if !blocked {
                room -= u64::from(cmd.bytes);
                paid[cmd.id] = cmd.age;
            }
        }
        cut += usize::from(blocked);
        first = ends[t];
    }
    assert_eq!(initial, debt);
    work.sort_unstable();
    print!(
        "{busy},{delayed},{cut},{},{},{},{},{}",
        work.iter().sum::<u64>() / NS,
        work[S / 2 - 1] / NS,
        work[S * 99 / 100 - 1] / NS,
        work[S * 999 / 1000 - 1] / NS,
        work[S - 1] / NS
    );
    for d in [&ideal, &paid] {
        let s = summarize(d);
        print!(
            ",{},{},{},{},{},{}",
            JOBS - s.completed,
            s.worst,
            s.longest,
            s.max_gap,
            s.stale,
            s.worst_stale
        );
    }
    println!();
}

pub(super) fn run(root: &Path, mode: &str) {
    let live = mode != "--clock";
    let m = Model::load(root);
    let carry: Vec<u64> = fs::read_to_string(root.join("carry.txt"))
        .unwrap()
        .split_whitespace()
        .map(|x| x.parse().unwrap())
        .collect();
    assert_eq!(carry.len(), TICKS);
    assert!(carry
        .iter()
        .zip(&m.slots[1])
        .all(|(c, &n)| c + n as u64 * (FEE as u64) < 13888));
    let packets = live.then(udp::packets);
    print!("trial,side,stride,prep,guard,late,lost,");
    if live {
        println!("{}", udp::HEADER)
    } else {
        println!("busy,delayed,cut,sum_ns,p50_ns,p99_ns,p999_ns,max_ns,ideal_miss,ideal_min,ideal_run,ideal_gap,ideal_stale,ideal_tail,miss,min,run,gap,stale,tail");
    }
    for trial in 0..4 {
        let gates = [format!("lag-1-{trial}.bin"), format!("early-{trial}.bin")]
            .map(|name| Gates::load(&m, &fs::read(root.join(name)).unwrap()));
        for side in 0..2 {
            for stride in -4..=0 {
                if live && (side != 1 || !matches!(stride, -2 | 0)) {
                    continue;
                }
                let fees = m.charges(side, stride);
                for i in 0..4 {
                    let (prep, guard) =
                        [(0, false), (0, true), (1, true), (1, false)][(i + trial) % 4];
                    let g = &gates[prep];
                    let input = Input {
                        gates: g,
                        slots: &m.slots[1],
                        fees: &fees,
                    };
                    let prefix = format!(
                        "{trial},{side},{stride},{prep},{},{},{},",
                        u8::from(guard),
                        g.late,
                        g.lost
                    );
                    if let Some(p) = &packets {
                        let order: &[usize] = if mode == "--udp" {
                            &[1]
                        } else if trial % 2 == 0 {
                            &[1, 2]
                        } else {
                            &[2, 1]
                        };
                        for &lanes in order {
                            print!("{prefix}");
                            udp::play(&input, guard, prep as u64, &carry, p, lanes);
                        }
                    } else {
                        print!("{prefix}");
                        measure(&input, guard, prep as u64, &carry);
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_serialization_boundary() {
        // 125 B take one microsecond at 1 Gbit/s, slightly longer at the
        // integer tick budget. One unit of lateness can cost the last byte.
        assert_eq!(available(125, 596, 125 * BYTE, 0), 596);
        assert_eq!(available(125, 596, 125 * BYTE + 1, 0), 595);
        assert_eq!(available(125, 596, 125 * BYTE + TICK, 1), 596);
        assert_eq!(available(0, 596, TICK, 0), 0);
        assert_eq!(available(0, 0, 0, 1), 0);
    }

    #[test]
    fn serial_worker_carries_work_across_seconds() {
        let trace = [0, 120, 180];
        let mut debt = cycle_debt(&trace, 100);
        assert_eq!(debt, 100);
        for t in trace {
            debt = (debt + t).saturating_sub(100)
        }
        assert_eq!(debt, 100);
    }

    #[test]
    #[should_panic]
    fn impossible_cpu_load() {
        cycle_debt(&[100, 101], 100);
    }
}
