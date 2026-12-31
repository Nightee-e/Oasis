//! Same mandatory IDs, times and input stream in every arm. Group three
//! captures before reporting, since the reference may be measured last.
use super::*;
#[allow(dead_code)]
#[path = "nested_calendar.rs"]
mod nested_calendar;
use nested_calendar::{Grant, Nested, HALF};

const ORDERS: [[usize; 3]; 6] = [
    [0, 1, 2],
    [2, 1, 0],
    [1, 2, 0],
    [0, 2, 1],
    [2, 0, 1],
    [1, 0, 2],
];

fn plans(prior: &Path, root: &Path, m: &Model, prep: usize) -> [Vec<Job>; 3] {
    let read = |p: &Path, f: &str| fs::read(p.join(f)).unwrap();
    let shared = |name: &str| {
        let bytes = read(root, name);
        assert_eq!(bytes, read(prior, name));
        bytes
    };
    let gate = ["original", "early"][prep];
    let name = format!("{gate}-rotated.bin");
    let lag = shared(&format!("{gate}-rotated-bounds.bin"));
    let phase = shared("phases.bin");
    let slots = shared("slots.bin");
    assert!(m
        .phase
        .iter()
        .copied()
        .eq(phase.iter().copied().map(u16::from)));
    assert!(covers_645(&slots));
    let carry: Vec<u16> = String::from_utf8(shared("carry.txt"))
        .unwrap()
        .split_whitespace()
        .map(|v| v.parse().unwrap())
        .collect();
    let data = read(root, &name);
    let cal = Nested::new(1, &read(prior, &name), &data, &phase, &slots, &carry, &lag).unwrap();
    let mut out = [Vec::new(), Vec::new(), Vec::new()];
    for t in 0..SECONDS * TICKS + 62 {
        for k in 0..slots[t % TICKS] {
            let Some(req) = cal.request(HALF - 1, t as u64, k) else {
                continue;
            };
            let n = req.nominal as usize;
            if n >= SECONDS * TICKS {
                continue;
            }
            let g = req.pair.group as usize;
            let mut permit = Grant {
                request: req,
                send_mask: 255,
                receive_mask: 255,
                sender_half: false,
                receiver_half: false,
            };
            let mixed = ((n / 100 + g) % 2 == 0, req.pair.right % 3 != 0);
            for (jobs, flags) in out.iter_mut().zip([(false, false), mixed, (true, true)]) {
                (permit.sender_half, permit.receiver_half) = flags;
                if req.permitted(&permit, req.nominal) {
                    jobs.push(job(
                        n,
                        u64::from(carry[t % TICKS]),
                        g,
                        t,
                        prep as u64,
                        lag[n / 100 % HZ * K + g],
                        k,
                    ));
                }
            }
        }
    }
    let expected = [[107430, 107655, 108116], [106932, 107194, 107770]][prep];
    for (jobs, n) in out.iter().zip(expected) {
        assert_eq!(jobs.len(), SECONDS * n);
        assert!(jobs.windows(2).all(|p| p[0].start + WIDTH <= p[1].start));
    }
    out
}

fn mask(bits: &[bool], required: &[bool]) -> Vec<bool> {
    assert_eq!(bits.len(), required.len());
    bits.iter()
        .zip(required)
        .map(|(&ok, &keep)| ok && keep)
        .collect()
}

fn groups(bits: &[bool]) -> Vec<bool> {
    bits.chunks_exact(FRAMES)
        .map(|row| floor(row) >= 79)
        .collect()
}

fn changes(old: &[bool], now: &[bool]) -> [usize; 2] {
    assert_eq!(old.len(), now.len());
    let mut change = [0, 0];
    for (&a, &b) in old.iter().zip(now) {
        if a != b {
            change[usize::from(a)] += 1;
        }
    }
    change
}

fn timely(fate: &[Fate]) -> Vec<bool> {
    fate.iter().map(|&x| x == Fate::Timely).collect()
}

fn stats(bits: &[bool]) -> [usize; 5] {
    let (count, min, run) = quality(bits);
    [
        count,
        min,
        run,
        floor(bits),
        groups(bits).into_iter().filter(|&x| x).count(),
    ]
}

const HEADER: &str = concat!(
    "trial,prep,mode,required,optional,absent,late_input,missed_gate,skipped,failed,lost,late,",
    "main8,min8,run8,floor8,groups8,main7,min7,run7,floor7,groups7,",
    "extra8,extra7,total_run,total_floor,total_groups,",
    "gain8,drop8,gain7,drop7,gain_groups,drop_groups,",
    "main244,extra244,floor244,total244,main246,extra246,floor246,total246"
);

fn report(trial: usize, prep: usize, order: [usize; 3], captures: [(Vec<Fate>, Vec<bool>); 3]) {
    let (base, base7) = &captures[order.iter().position(|&mode| mode == 0).unwrap()];
    let required: Vec<_> = base.iter().map(|&x| x != Fate::Unselected).collect();
    let n = required.iter().filter(|&&x| x).count();
    let base8 = timely(base);
    let ok = groups(&base8);
    for (mode, (fate, seven)) in order.into_iter().zip(&captures) {
        let mut counts = [0usize; 10];
        let mut optional = 0;
        for (&x, &keep) in fate.iter().zip(&required) {
            if keep {
                assert!(x != Fate::Unselected && x != Fate::LateCall);
                counts[x as usize] += 1;
            } else if x != Fate::Unselected {
                optional += 1;
            }
        }
        let all = timely(fate);
        let main = mask(&all, &required);
        let main7 = mask(seven, &required);
        let eight = stats(&main);
        let early = stats(&main7);
        let total = stats(&all);
        let mut row = vec![trial, prep, mode, n, optional];
        for x in [
            Fate::Absent,
            Fate::LateInput,
            Fate::Gate,
            Fate::Skipped,
            Fate::Failed,
            Fate::Lost,
            Fate::LateDecode,
        ] {
            row.push(counts[x as usize]);
        }
        row.extend(eight);
        row.extend(early);
        row.extend([
            total[0] - eight[0],
            quality(seven).0 - early[0],
            total[2],
            total[3],
            total[4],
        ]);
        row.extend(changes(&base8, &main));
        row.extend(changes(base7, &main7));
        row.extend(changes(&ok, &groups(&main)));
        for g in [244, 246] {
            let r = g * FRAMES..(g + 1) * FRAMES;
            let a = &main[r.clone()];
            let b = &all[r];
            let got = quality(a).0;
            row.extend([got, quality(b).0 - got, floor(a), floor(b)]);
        }
        assert_eq!(row.len(), HEADER.split(',').count());
        println!(
            "{}",
            row.iter()
                .map(usize::to_string)
                .collect::<Vec<_>>()
                .join(",")
        );
    }
}

pub(crate) fn run(input: &Path, prior: &Path, root: &Path) {
    let (m, _) = load(input);
    let jobs = [0, 1].map(|p| plans(prior, root, &m, p));
    let packets = udp::packets();
    let frames = frames();
    println!("{HEADER}");
    for (trial, order) in ORDERS.into_iter().enumerate() {
        for prep in [trial % 2, 1 - trial % 2] {
            let captures = order.map(|mode| {
                measure(
                    &m,
                    &jobs[prep][mode],
                    &frames,
                    &packets,
                    2,
                    Policy::Skip,
                    Mode::Nested,
                )
            });
            report(trial, prep, order, captures);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_order_once() {
        let mut orders = ORDERS;
        for mut row in orders {
            row.sort();
            assert_eq!(row, [0, 1, 2]);
        }
        orders.sort();
        assert!(orders.windows(2).all(|w| w[0] != w[1]));
    }

    #[test]
    fn do_not_credit_optional_receipts_to_required_ids() {
        let required = [true, true, false, false];
        let off = [true, false, false, false];
        let mixed = [false, true, true, false];
        assert_eq!(changes(&off, &mask(&mixed, &required)), [1, 1]);
        assert_eq!(changes(&off, &off), [0, 0]);
        assert_eq!(changes(&off, &mixed), [2, 1]);
    }

    #[test]
    fn one_optional_receipt_can_rescue_only_its_own_group() {
        let mut bits = vec![true; FRAMES * 2];
        bits[FRAMES - 12..FRAMES + 12].fill(false);
        assert_eq!(groups(&bits), [false, false]);
        bits[FRAMES - 1] = true;
        assert_eq!(groups(&bits), [true, false]);
        assert_eq!(floor(&bits), 78);
    }
}
