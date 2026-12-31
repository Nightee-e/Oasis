//! Offline line protocol, one [bytes_per_sec,burst,fixed,jobs] case per line.
#[path = "../src/reserved_gate.rs"]
mod reserved_gate;

use governor::{clock::FakeRelativeClock, RateLimiter};
use reserved_gate::ReservedGate;
use std::{
    error::Error,
    io::{self, BufRead},
    num::NonZeroU32,
    time::Duration,
};

type Case = (u64, u32, Vec<(u64, u32)>, Vec<(u64, u64, u32)>);

fn check((rate, burst, mut events, jobs): Case) -> Result<Vec<Option<u64>>, &'static str> {
    let mut gate = ReservedGate::new(rate, burst, events.clone())?;
    let clock = FakeRelativeClock::default();
    let quota = gate.quota();
    let limiter = RateLimiter::direct_with_clock(quota, clock.clone());
    let mut booked = Vec::with_capacity(jobs.len());
    for (release, due, size) in jobs {
        let result = gate.place(release, due, size)?;
        booked.push(result);
        if let Some(t) = result {
            events.push((t, size))
        }
    }
    events.sort_unstable();
    let mut now = 0;
    for (t, n) in events {
        if t > u64::MAX - burst as u64 * 1_000_000_000u64.div_ceil(rate) {
            return Err("virtual clock overflow");
        }
        clock.advance(Duration::from_nanos(t - now));
        now = t;
        if !matches!(limiter.check_n(NonZeroU32::new(n).unwrap()), Ok(Ok(()))) {
            return Err("governor denied a reservation");
        }
    }
    Ok(booked)
}

fn main() -> Result<(), Box<dyn Error>> {
    for line in io::stdin().lock().lines() {
        let row: Case = serde_json::from_str(&line?)?;
        println!("{}", serde_json::to_string(&check(row)?)?);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn actual_governor() {
        let plan = check((
            100_000_000,
            4,
            vec![(10, 2), (20, 3)],
            vec![(1, 29, 1), (1, 30, 1), (11, 40, 1)],
        ))
        .unwrap();
        assert_eq!(plan, vec![None, Some(30), Some(40)]);
    }
}
