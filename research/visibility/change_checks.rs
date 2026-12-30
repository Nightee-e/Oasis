//! Slower reference: unpack every appointment, enumerate each nominal boundary
//! and every 90-generation sliding window. Does not use change planner internals.
use crate::calendar_change::{Change, Limits, MISMATCH, TOO_EARLY, AGE, GAP, RUN, FLOOR, POSITION};
use crate::shared_calendar::{GROUPS, JOBS, TICKS};
use super::Inputs;

const IDLE: u16 = 0xffff;

fn decode(input: &Inputs) -> Vec<u16> {
    let mut slots = vec![IDLE; JOBS];
    let mut index = 0;
    for (t, &n) in input.slots.iter().enumerate() {
        for k in 0..n {
            let mut g = 0usize;
            for bit in 0..11 {
                let p = index * 11 + bit;
                g |= usize::from((input.data[p / 8] >> (p % 8)) & 1) << bit;
            }
            index += 1;
            if g == 2047 {continue;}
            let phase = input.phase[g] as usize;
            let w = (t + 100 - phase) % 100;
            let i = ((t + TICKS - w) % TICKS / 100) * GROUPS + g;
            assert_eq!(slots[i], IDLE);
            assert!((input.lag[i] as usize..=62).contains(&w));
            slots[i] = w as u16 * 32 + k as u16;
        }
    }
    assert_eq!(index, JOBS);
    slots
}

fn lower(a: &[u16], b: &[u16], first: usize) -> usize {
    let mut count = b.iter().filter(|&&x| x != IDLE).count();
    let mut result = count;
    for d in 1..=90 {
        let index = (first + 90 - d) % 90;
        count += usize::from(a[index] != IDLE);
        count -= usize::from(b[index] != IDLE);
        result = result.min(count);
    }
    result
}

fn steady(times: &[u16]) -> (usize, Limits) {
    let mut floor = 90;
    let mut limits = Limits::default();
    for g in 0..GROUPS {
        let list: Vec<_> = times[g..].iter().step_by(GROUPS).copied().collect();
        floor = floor.min(list.iter().filter(|&&x|x != IDLE).count());
        for i in 90..180 {
            let n = list[i - 90];
            if n == IDLE {continue;}
            let j = (i-90..i).rev().find(|&p| list[p%90] != IDLE).unwrap();
            let age = (i - j)*100 + n as usize / 32 + 10;
            limits.age = limits.age.max(age);
            limits.gap = limits.gap.max(age - 10 - list[j%90] as usize / 32);
            limits.run = limits.run.max(i - j - 1);
        }
    }
    (floor, limits)
}

pub(super) fn validate(old: &Inputs, new: &Inputs, plan: &Change) {
    let a = decode(old);
    let b = decode(new);
    let (n, lim) = steady(&b);
    let floor = n.min(steady(&a).0);
    assert_eq!(floor, plan.floor());
    assert_eq!(lim, plan.limits());
    let mut flags = vec![0u8; TICKS];
    let mut shared = vec![true; TICKS];
    for g in 0..GROUPS {
        let x: Vec<_> = a[g..].iter().step_by(GROUPS).copied().collect();
        let y: Vec<_> = b[g..].iter().step_by(GROUPS).copied().collect();
        for j in 0..90 {
            let nominal = 2*TICKS + 100*j + old.phase[g] as usize;
            if x[j] != y[j] {
                for pos in [x[j],y[j]] {
                    if pos != IDLE {shared[(nominal + pos as usize / 32) % TICKS] = false;}
                }
            }
            let floor_bad = lower(&x, &y, (j + 1) % 90) < floor;
            let mut prev = j + 90;
            while x[prev%90] == IDLE {prev -= 1;}
            let mut next = j + 90;
            while y[next%90] == IDLE {next += 1;}
            for d in 1..=100 {
                let f = &mut flags[(nominal + d) % TICKS];
                let pending_a = x[j] != IDLE && x[j] as usize / 32 >= d;
                let pending_b = y[j] != IDLE && y[j] as usize / 32 >= d;
                if pending_a != pending_b {*f |= MISMATCH;}
                if (pending_a || pending_b) && x[j] != y[j] {*f |= POSITION;}
                if pending_a && pending_b && y[j] / 32 < u16::from(old.lag[j*GROUPS+g]) {
                    *f |= TOO_EARLY;
                }
                if floor_bad {*f |= FLOOR;}
                let mut p = prev;
                if pending_a {
                    p -= 1;
                    while x[p%90] == IDLE {p -= 1;}
                }
                if next == j + 90 && !pending_b {
                    next += 1;
                    while y[next%90] == IDLE {next += 1;}
                }
                if next <= p {
                    *f |= MISMATCH;
                } else {
                    let age = 100*(next - p) + 10 + y[next%90] as usize / 32;
                    if age > lim.age {*f |= AGE;}
                    if age - 10 - x[p%90] as usize / 32 > lim.gap {*f |= GAP;}
                    if next-p-1 > lim.run {*f |= RUN;}
                }
            }
        }
    }
    for c in 0..TICKS {
        assert_eq!(flags[c], plan.failures(c as u64), "{} -> {} at {c}", old.label, new.label);
        let right = (0..TICKS).take_while(|&k| shared[(c+k)%TICKS]).count();
        let left = (1..=TICKS).take_while(|&k| shared[(c+TICKS-k)%TICKS]).count();
        assert_eq!(right, usize::from(plan.slack(c as u64)));
        assert_eq!(left, usize::from(plan.lead(c as u64)));
    }
}
