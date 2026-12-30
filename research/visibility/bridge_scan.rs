use super::Inputs;
use crate::calendar_change::{Bridge, Change};
use crate::shared_calendar::{Calendar, GROUPS, TICKS};
use std::path::Path;

pub(super) fn run(stable: &Path, middle: &Path, split: bool) {
    println!("from,to,direct,via,cut,spread,first_floor,second_floor,old,middle,new,age,gap,run");
    let period = TICKS as u64;
    for (old, new) in [("original", "early"), ("early", "original")] {
        let cut = match (split, new) {
            (true, "early") => 1533,
            (true, _) => 5133,
            _ => 6033,
        };
        let c = 3 * period + cut;
        let end = c + period;
        let read = |dir, gate, rev| Inputs::read(&[dir; 4], &format!("{gate}-stable"), rev);
        let a = read(stable, old, 31);
        let x = read(middle, new, 32);
        let b = read(stable, new, 33);
        assert_eq!(x.lag, b.lag);
        let direct = Change::prepare(a.load(), b.load()).unwrap();
        assert!(direct.earliest(c, 0).is_none());
        assert!(direct.arm(c, 0, c).is_err());
        let bridge = Bridge::prepare(a.load(), x.load(), b.load()).unwrap();
        let (enter, exit) = bridge.legs();
        super::change_checks::validate(&a, &x, enter);
        super::change_checks::validate(&x, &b, exit);
        assert_eq!(enter.limits(), exit.limits());
        let n = (0..period).filter(|&t| enter.failures(t) == 0 && exit.failures(t) == 0).count();
        let spread = enter.slack(c).min(exit.slack(end));
        let h = u64::from(spread);
        assert_eq!(spread, 116);
        let fast = bridge.arm(c, spread, c, end).unwrap();
        let slow = bridge.arm(c, spread, c+h, end+h).unwrap();
        let mixed = bridge.arm(c, spread, c+17, end+113).unwrap();
        assert!(bridge.arm(c, spread+1, c, end).is_err());
        assert!(bridge.arm(c, spread, c, end+h+1).is_err());
        assert!(bridge.arm(c, spread, c-1, end).is_err());
        let tables = [&a, &x, &b].map(|i| Calendar::new(&i.data, &i.phase, &i.slots, &i.lag).unwrap());
        let mut history = vec![[0u8;270];GROUPS];
        let mut total = [0usize;3];
        for t in c-period..end+period+62 {
            for k in 0..a.slots[t as usize % TICKS] {
                let item = fast.get(t,k);
                assert_eq!(item, slow.get(t,k));
                assert_eq!(item, mixed.get(t,k));
                let mut expected = None;
                for (i, cal) in tables.iter().enumerate() {
                    if let Some(job) = cal.get(t,k) {
                        let owner = usize::from(job.nominal >= c) + usize::from(job.nominal >= end);
                        if owner == i {
                            assert!(expected.is_none());
                            expected = Some((job, 31 + i as u64));
                        }
                    }
                }
                assert_eq!(item.map(|v| (v.job, v.revision)), expected);
                let Some(v) = item else {continue};
                let stamp = v.job.nominal;
                if !(c-period..end+period).contains(&stamp) {continue;}
                let g = v.job.group as usize;
                let j = ((stamp-(c-period))/100) as usize;
                assert_eq!(v.revision,31 + (j / 90) as u64);
                let profile = [&a,&x,&b][j / 90];
                let lag = profile.lag[(stamp / 100 % 90) as usize * GROUPS + g];
                assert!((u64::from(lag)..=62).contains(&(t-stamp)));
                assert_eq!(history[g][j],0);
                history[g][j] = (10 + t - stamp) as u8;
                total[j/90] += 1;
            }
        }
        let (mut left, mut right) = (90usize,90usize);
        let (mut peak, mut gap, mut run) = (0,0,0);
        for row in history {
            for (i, window) in row.windows(90).enumerate() {
                let received = window.iter().filter(|&&value|value > 0).count();
                if i <= 90 {left = left.min(received);}
                if i >= 90 {right = right.min(received);}
            }
            let mut prev = None;
            for (j, &v) in row.iter().enumerate() {
                if v == 0 {continue;}
                if j >= 90 {
                    let last: usize = prev.unwrap();
                    let age = (j-last)*100 + usize::from(v);
                    peak = peak.max(age);
                    gap = gap.max(age-usize::from(row[last]));
                    run = run.max(j-last-1);
                }
                prev = Some(j);
            }
        }
        assert_eq!(left, enter.floor());
        assert_eq!(right, exit.floor());
        let m = exit.limits();
        assert!(peak <= m.age && gap <= m.gap && run <= m.run);
        assert_eq!(total[1], total[2]);
        println!("{old},{new},0,{n},{cut},{spread},{left},{right},{},{},{},{peak},{gap},{run}",
                 total[0],total[1],total[2]);
    }
}
