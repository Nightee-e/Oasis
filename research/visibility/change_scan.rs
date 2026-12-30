//! Offline calendar change acceptance scan. No live protocol traffic.
mod shared_calendar;
mod calendar_change;
mod change_checks;
mod bridge_scan;

use std::{env, fs, path::Path};
use calendar_change::{Change, Version, MISMATCH, TOO_EARLY, AGE, GAP, RUN, POSITION};
use shared_calendar::TICKS;

struct Inputs {
    label: String,
    version: u64,
    data: Vec<u8>,
    slots: Vec<u8>,
    phase: Vec<u8>,
    lag: Vec<u8>,
}

impl Inputs {
    fn read(dirs: &[&Path], key: &str, version: u64) -> Self {
        let (gate, ty) = key.split_once('-').unwrap();
        let (n, bound) = match ty {
            "edf" => (0, "rotated"),
            "peak" => (2, "rotated"),
            "stable" => (3, "rotated"),
            _ => (1, ty),
        };
        let read = |name: &str| fs::read(dirs[n].join(name)).unwrap();
        Self {
            label: key.to_string(), version,
            data: read(&format!("{gate}-{bound}.bin")),
            slots: read("slots.bin"), phase: read("phases.bin"),
            lag: read(&format!("{gate}-{bound}-bounds.bin")),
        }
    }
    fn load(&self) -> Version<'_> {
        Version::load(self.version, 1, &self.data, &self.slots, &self.phase, &self.lag).unwrap()
    }
}

fn wait(valid: &[usize]) -> String {
    if valid.is_empty() {return String::new();}
    let mut longest = valid[0] + TICKS - valid[valid.len()-1];
    for x in valid.windows(2) {longest = longest.max(x[1] - x[0]);}
    (longest - 1).to_string()
}

fn compare(dirs: &[&Path], from: &str, to: &str, check: bool) {
    let a = Inputs::read(dirs, from, 7);
    let b = Inputs::read(dirs, to, 8);
    let v = Change::prepare(a.load(), b.load()).unwrap();
    let m = v.limits();
    let n = |mask| (0..TICKS as u64).filter(|&t| v.failures(t) & mask == 0).count();
    let id = MISMATCH;
    let ready = id | TOO_EARLY;
    let fresh = ready | AGE | RUN;
    let bounded = fresh | GAP;
    let mut cols = vec![from.to_owned(), to.to_owned()];
    cols.extend([v.floor(), m.age, m.gap, m.run, n(id), n(ready), n(fresh), n(bounded)]
                .iter().map(usize::to_string));
    cols.push(n(id | POSITION).to_string());
    cols.push(n(bounded | POSITION).to_string());
    let mut best = None;
    for delay in [0u16, 18, 90, 450, 900] {
        let valid: Vec<usize> = (0..TICKS)
            .filter(|&t| v.failures(t as u64) == 0 && v.slack(t as u64) >= delay).collect();
        if delay == 0 {
            best = valid.iter().copied().max_by_key(|&t| (v.slack(t as u64), TICKS-t));
        }
        cols.push(valid.len().to_string());
        cols.push(wait(&valid));
        let first = v.earliest(2 * TICKS as u64, delay);
        assert_eq!(first, valid.first().map(|&t| (2*TICKS+t) as u64));
    }
    if let Some(t) = best {
        let c = (2*TICKS + t) as u64;
        let h = v.slack(c);
        cols.extend([t.to_string(), h.to_string()]);
        let first = v.arm(c, h, c).unwrap();
        let last = v.arm(c, h, c + h as u64).unwrap();
        assert!(v.arm(c, h, c + h as u64 + 1).is_err());
        for u in c - 64..c + h as u64 + 65 {
            for k in 0..a.slots[u as usize % TICKS] {
                let x = first.get(u,k);
                assert_eq!(x, last.get(u,k));
                if let Some(x) = x {
                    assert_eq!(x.revision, if x.job.nominal < c {a.version} else {b.version});
                }
            }
        }
    } else {
        cols.extend([String::new(), String::new()]);
    }
    let symmetric = (0..TICKS as u64).filter(|&t| v.failures(t) == 0)
        .map(|t| (v.lead(t).min(v.slack(t)), std::cmp::Reverse(t))).max();
    if let Some((h, std::cmp::Reverse(t))) = symmetric {
        let c = t + 3*TICKS as u64;
        let first = v.arm_window(c,h,h,c-u64::from(h)).unwrap();
        let last = v.arm_window(c,h,h,c+u64::from(h)).unwrap();
        for tick in c-u64::from(h)..c+u64::from(h) {
            for k in 0..a.slots[tick as usize % TICKS] {
                assert_eq!(first.get(tick,k),last.get(tick,k));
            }
        }
        assert!(v.arm_window(c,h+1,h+1,c).is_err());
        cols.extend([t.to_string(), h.to_string()]);
    } else {
        cols.extend([String::new(), String::new()]);
    }
    if check {change_checks::validate(&a, &b, &v);}
    println!("{}", cols.join(","));
}

fn main() {
    let args: Vec<_> = env::args_os().collect();
    if args.len() == 4 && (args[1] == "--bridge" || args[1] == "--bridge-split") {
        return bridge_scan::run(Path::new(&args[2]), Path::new(&args[3]), args[1] == "--bridge-split");
    }
    assert!(args.len()==5 || (args.len()==6 && args[5]=="--check"),
            "change_scan PLANS BALANCED PEAK STABLE [--check]");
    let paths = args[1..5].iter().map(Path::new).collect::<Vec<_>>();
    let check = args.len() == 6;
    println!("from,to,floor,age,gap,run,exact,ready,age_run,timed,strict,timed_strict,n0,wait0,n18,wait18,n90,wait90,n450,wait450,n900,wait900,first_longest,span,center,radius");
    let both = |a: &str, b: &str| {
        compare(&paths, a, b, check);
        compare(&paths, b, a, check);
    };
    for gate in ["original", "early"] {
        let name = |kind: &str| format!("{gate}-{kind}");
        for (a, b) in [("edf","peak"), ("edf","stable"), ("peak","stable"),
                       ("aligned","rotated"), ("rotated","uniform"),
                       ("aligned","stable"), ("stable","uniform")] {
            both(&name(a), &name(b));
        }
    }
    for ty in ["peak","stable","aligned","rotated","uniform"] {
        both(&format!("original-{ty}"), &format!("early-{ty}"));
    }
}
