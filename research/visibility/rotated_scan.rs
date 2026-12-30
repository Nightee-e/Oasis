//! Replay two rotated schedules in service order, including the second boundary.
//! Compare actual delivery identities to Win's selection and all eight summary fields.
mod shared_calendar;
use shared_calendar::{Calendar, GROUPS, JOBS, TICKS};
use std::{env, fs, path::Path};

fn replay(calendar: &Calendar, slots: &[u8], expected: &[u128]) -> [u64; 8] {
    let mut last = vec![None; GROUPS];
    let mut seen = vec![0u128; GROUPS];
    let (mut count, mut run, mut stale, mut peak, mut gap) = (0, 0, 0, 0, 0);
    // Use one complete warm-up cycle after the cold-start seam.
    for t in TICKS..3 * TICKS {
        let n = slots[t % TICKS];
        for k in 0..n {
            let Some(x) = calendar.get(t as u64, k) else {continue};
            let g = usize::from(x.group);
            let generated = x.nominal; // origin is shifted by 9 ticks in 'get'
            let completed = t as u64 + 10;
            if t >= 2 * TICKS {
                let (prev, done) = last[g].expect("missing previous delivery");
                assert!(generated > prev && (generated - prev) % 100 == 0);
                let bit = 1u128 << (generated / 100 % 90);
                assert_eq!(seen[g] & bit, 0);
                seen[g] |= bit;
                count += 1;
                run = run.max((generated - prev) / 100 - 1);
                stale += (completed - prev).saturating_sub(270);
                peak = peak.max(completed - prev);
                gap = gap.max(completed - done);
            }
            last[g] = Some((generated, completed));
        }
        assert_eq!(calendar.get(t as u64, n), None);
    }
    assert_eq!(seen, expected);
    let worst = seen.iter().map(|x| x.count_ones()).min().unwrap() as u64;
    let empty = seen.iter().filter(|&&x| x == 0).count() as u64;
    [count, JOBS as u64 - count, worst, run, empty, stale, peak, gap]
}

fn main() {
    let args = env::args_os().collect::<Vec<_>>();
    assert_eq!(args.len(), 3, "rotated_scan DIRECTORY WIN_SELECTION_CSV");
    let base = Path::new(&args[1]);
    let masks = fs::read_to_string(&args[2]).unwrap();
    let (file, variant, columns, start) = if base.join("retime.csv").exists() {
        ("retime.csv", "stable", [1, 2], 2)
    } else if base.join("rotated-age.csv").exists() {
        ("rotated-age.csv", "direct", [1, 3], 2)
    } else {
        ("shared-schedule.csv", "rotated", [1, 2], 4)
    };
    let report = fs::read_to_string(base.join(file)).unwrap();
    let slots = fs::read(base.join("slots.bin")).unwrap();
    let phases = fs::read(base.join("phases.bin")).unwrap();
    for (gate, column) in [("original", columns[0]), ("early", columns[1])] {
        let data = fs::read(base.join(format!("{gate}-rotated.bin"))).unwrap();
        let lag = fs::read(base.join(format!("{gate}-rotated-bounds.bin"))).unwrap();
        let calendar = Calendar::new(&data, &phases, &slots, &lag).unwrap();
        let mut expected = Vec::new();
        for (g, line) in masks.lines().skip(1).enumerate() {
            let fields: Vec<_> = line.split(',').collect();
            assert_eq!(fields[0].parse::<usize>().unwrap(), g);
            expected.push(u128::from_str_radix(fields[column], 16).unwrap());
        }
        let stats = replay(&calendar, &slots, &expected);
        let key = format!("{gate},{variant},");
        let row = report.lines().find(|x| x.starts_with(&key)).unwrap();
        let reference: Vec<u64> = row.split(',').skip(start).take(8)
            .map(|x| x.parse().unwrap()).collect();
        assert_eq!(stats.as_slice(), reference);
        println!("{gate} {stats:?}");
    }
}
