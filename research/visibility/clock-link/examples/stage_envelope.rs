//! Offline FIFO admission audit. Only relative nanoseconds and charged bytes.
//! Run: cargo run --locked --release --example stage_envelope -- 56 < arrivals.csv
use governor::{
    clock::{Clock, FakeRelativeClock},
    Quota, RateLimiter,
};
use serde_json::json;
use std::{
    io::{self, BufRead},
    num::NonZeroU32,
    time::Duration,
};
const SECOND: u64 = 1_000_000_000;
const BURST: u64 = 2048;
type Item = (u64, u32);

#[derive(Debug, PartialEq, Eq)]
struct Peak {
    charge_ns: u128,
    span_ns: u64,
    bytes: u64,
}

// Maximum over all contiguous windows, including all packets at equal times.
// Discard the previous prefix as soon as its credit has completely refilled.
fn excess(trace: &[Item], period: u64) -> Peak {
    let mut best = Peak {
        charge_ns: 0,
        span_ns: 0,
        bytes: 0,
    };
    let (mut start, mut prev, mut bytes, mut work) = (0, 0, 0u64, 0u128);
    for &(at, n) in trace {
        work = work.saturating_sub((at - prev) as u128);
        if work == 0 {
            start = at;
            bytes = 0
        }
        bytes += n as u64;
        work += n as u128 * period as u128;
        if work > best.charge_ns {
            best = Peak {
                charge_ns: work,
                span_ns: at - start,
                bytes,
            }
        }
        prev = at;
    }
    best
}

fn max_bytes(trace: &[Item], span: u64) -> u64 {
    let (mut first, mut sum, mut peak) = (0usize, 0u64, 0u64);
    for &(at, n) in trace {
        sum += n as u64;
        while at - trace[first].0 > span {
            sum -= trace[first].1 as u64;
            first += 1;
        }
        peak = peak.max(sum);
    }
    peak
}

// Return the least whole B/s whose ceil(ns/byte) fits this finite trace.
// Even 1 ns/byte cannot admit an overfull simultaneous batch.
fn minimum_rate(trace: &[Item]) -> Option<u64> {
    let fits = |p: u64| excess(trace, p).charge_ns <= p as u128 * BURST as u128;
    if !fits(1) {
        return None;
    }
    let (mut lo, mut hi) = (1, SECOND + 1);
    while lo + 1 < hi {
        let mid = (lo + hi) / 2;
        if fits(mid) {
            lo = mid
        } else {
            hi = mid
        }
    }
    Some(SECOND.div_ceil(lo))
}

fn replay(trace: &[Item], period: u64) -> (usize, u64) {
    let clock = FakeRelativeClock::default();
    let quota = Quota::with_period(Duration::from_nanos(period))
        .unwrap()
        .allow_burst(NonZeroU32::new(BURST as u32).unwrap());
    let limiter = RateLimiter::direct_with_clock(quota, clock.clone());
    let (mut now, mut count, mut worst) = (0u64, 0, 0);
    for &(at, n) in trace {
        if at > now {
            clock.advance(Duration::from_nanos(at - now));
            now = at;
        }
        let size = NonZeroU32::new(n).unwrap();
        if let Err(until) = limiter.check_n(size).unwrap() {
            let wait = until.wait_time_from(clock.now());
            clock.advance(wait);
            now += wait.as_nanos() as u64;
            assert!(limiter.check_n(size).unwrap().is_ok());
        }
        if now > at {
            count += 1;
        }
        worst = worst.max(now - at);
    }
    (count, worst)
}

fn audit(trace: &[Item], kib: u64) -> Result<serde_json::Value, &'static str> {
    if trace.is_empty() || kib == 0 || kib > SECOND / 1024 {
        return Err("invalid rate or empty trace");
    }
    if trace.windows(2).any(|w| w[0].0 > w[1].0) {
        return Err("nonmonotonic times");
    }
    if trace.iter().any(|&(_, n)| !(1..=BURST as u32).contains(&n)) {
        return Err("invalid packet size");
    }
    let period = SECOND.div_ceil(kib * 1024);
    let total: u128 = trace.iter().map(|&(_, n)| n as u128).sum();
    if total * period as u128 + trace.last().unwrap().0 as u128 > u64::MAX as u128 {
        return Err("clock overflow");
    }
    let peak = excess(trace, period);
    let wait = peak
        .charge_ns
        .saturating_sub(BURST as u128 * period as u128);
    let (delayed, worst) = replay(trace, period);
    if wait != worst as u128 {
        return Err("governor mismatch");
    }
    let windows: Vec<_> = [0, 1, 8, 25, 50, 100, 250, 400, 1000]
        .into_iter()
        .map(|ms: u64| {
            let bytes = max_bytes(trace, ms * 1_000_000);
            json!({"ms":ms,"bytes":bytes,"slack":(BURST+ms*1_000_000/period) as i64-bytes as i64})
        })
        .collect();
    Ok(
        json!({"kib":kib,"period_ns":period,"charged_bytes":total as u64,
    "packets":trace.len(),"peak_bytes":peak.bytes,"peak_span_ns":peak.span_ns,
    "needed_burst":peak.charge_ns.div_ceil(period as u128) as u64,
    "delayed":delayed,"wait_ns":worst,"min_Bps":minimum_rate(trace),"windows":windows}),
    )
}

fn read(input: impl BufRead) -> Result<Vec<Item>, &'static str> {
    let mut lines = input.lines();
    if lines.next().transpose().map_err(|_| "input")?.as_deref() != Some("at_ns,bytes") {
        return Err("expected at_ns,bytes");
    }
    let mut v = Vec::new();
    for line in lines {
        let line = line.map_err(|_| "input")?;
        let (a, n) = line.split_once(',').ok_or("row")?;
        v.push((
            a.parse().map_err(|_| "time")?,
            n.parse().map_err(|_| "length")?,
        ));
    }
    Ok(v)
}

fn main() -> Result<(), &'static str> {
    let k = std::env::args()
        .nth(1)
        .and_then(|a| a.parse().ok())
        .ok_or("expected integer KiB/s")?;
    let events = read(io::stdin().lock())?;
    println!("{}", audit(&events, k)?);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_edges() {
        let rate = 56;
        let p = SECOND.div_ceil(rate * 1024);
        for (dt, wait) in [(0, p), (p - 1, 1), (p, 0), (p + 1, 0)] {
            let row = audit(&[(0, 2048), (dt, 1)], rate).unwrap();
            assert_eq!(row["wait_ns"], wait);
            assert_eq!(row["min_Bps"].is_null(), dt == 0);
        }
        assert_eq!(
            max_bytes(&[(0, 1), (8_000_000, 2), (8_000_001, 4)], 8_000_000),
            6
        );
    }
    #[test]
    fn invalid() {
        for v in [
            vec![],
            vec![(1, 0)],
            vec![(1, 2049)],
            vec![(1, 1), (0, 1)],
            vec![(u64::MAX, 1)],
        ] {
            assert!(audit(&v, 56).is_err())
        }
        assert!(read("at_ns,bytes\n1,23,4".as_bytes()).is_err());
    }
    #[test]
    fn exhaustive() {
        for mut mask in 0usize..6usize.pow(5) {
            let mut at = 0;
            let mut trace = Vec::new();
            for _ in 0..5 {
                at += [0, 1_000_000, 18_000_000][mask % 3];
                trace.push((at, [1100, 500][(mask / 3) % 2]));
                mask /= 6;
            }
            let p = SECOND.div_ceil(56 * 1024);
            let mut largest = 0;
            for i in 0..5 {
                for j in i..5 {
                    let bytes = trace[i..=j].iter().map(|z| z.1 as u128).sum::<u128>();
                    largest = largest
                        .max((bytes * p as u128).saturating_sub((trace[j].0 - trace[i].0) as u128));
                }
            }
            let peak = excess(&trace, p);
            assert_eq!(peak.charge_ns, largest);
            assert_eq!(peak.bytes * p - peak.span_ns, largest as u64);
            assert_eq!(
                replay(&trace, p).1,
                (largest as u64).saturating_sub(BURST * p)
            );
            if let Some(rate) = minimum_rate(&trace) {
                assert_eq!(replay(&trace, SECOND.div_ceil(rate)).1, 0);
                if rate > 1 {
                    assert!(replay(&trace, SECOND.div_ceil(rate - 1)).1 > 0);
                }
            } else {
                assert!(replay(&trace, 1).1 > 0);
            }
        }
    }
}
