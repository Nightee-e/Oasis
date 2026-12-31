//! Fixed charges have priority over optional jobs on a full governor quota.
//! All times are relative nanoseconds on one monotonic clock. This only plans
//! admissions. Account for separate ACK/control charges in the caller.
use governor::Quota;
use std::{num::NonZeroU32, time::Duration};

#[derive(Debug)]
pub struct ReservedGate {
    fixed: Vec<(u64, u32)>,
    latest: Vec<u128>,
    period: u64,
    capacity: NonZeroU32,
    cursor: usize,
    finish: u128,
    last: u64,
}

impl ReservedGate {
    pub fn new(
        bytes_per_second: u64,
        burst: u32,
        fixed: Vec<(u64, u32)>,
    ) -> Result<Self, &'static str> {
        if bytes_per_second == 0 || bytes_per_second > 1_000_000_000 {
            return Err("rate outside supported range");
        }
        let capacity = NonZeroU32::new(burst).ok_or("empty bucket")?;
        let period = 1_000_000_000u64.div_ceil(bytes_per_second);
        let credit = u128::from(period) * u128::from(burst);
        let mut latest = vec![0u128; fixed.len()];
        let mut bound = u128::MAX;
        for (i, &(at, bytes)) in fixed.iter().enumerate().rev() {
            if bytes == 0 || bytes > burst || (i > 0 && fixed[i - 1].0 > at) {
                return Err("invalid fixed charge");
            }
            let t = u128::from(at);
            let work = u128::from(bytes) * u128::from(period);
            bound = bound.min(t + credit);
            if bound < t + work {
                return Err("fixed reservations exceed quota");
            }
            bound -= work;
            latest[i] = bound;
        }
        Ok(Self {
            fixed,
            latest,
            period,
            capacity,
            cursor: 0,
            finish: 0,
            last: 0,
        })
    }

    pub fn quota(&self) -> Quota {
        Quota::with_period(Duration::from_nanos(self.period))
            .unwrap()
            .allow_burst(self.capacity)
    }

    /// Reserve the earliest available time in [release, deadline] following
    /// earlier accepted jobs. Rejection is atomic. Same-time charges share credit.
    pub fn place(
        &mut self,
        release: u64,
        deadline: u64,
        bytes: u32,
    ) -> Result<Option<u64>, &'static str> {
        if bytes == 0 || bytes > self.capacity.get() || release > deadline {
            return Err("invalid optional charge");
        }
        let mut cursor = self.cursor;
        let mut finish = self.finish;
        let mut last = self.last.max(release);
        let room = u128::from(self.capacity.get() - bytes) * u128::from(self.period);
        loop {
            let start = u128::from(last).max(finish.saturating_sub(room));
            if start > u128::from(deadline) {
                return Ok(None);
            }
            let new_finish = finish.max(start) + u128::from(bytes) * u128::from(self.period);
            if let Some(&(fixed_at, charge)) = self.fixed.get(cursor) {
                if u128::from(fixed_at) <= start || new_finish > self.latest[cursor] {
                    finish = finish.max(u128::from(fixed_at))
                        + u128::from(charge) * u128::from(self.period);
                    last = last.max(fixed_at);
                    cursor += 1;
                    continue;
                }
            }
            self.cursor = cursor;
            self.finish = new_finish;
            self.last = start as u64;
            return Ok(Some(self.last));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn invalid() {
        for slots in [
            vec![(0, 4), (0, 1)],
            vec![(4, 2), (3, 2)],
            vec![(0, 0)],
            vec![(0, 5)],
            vec![(0, 4), (9, 1)],
        ] {
            assert!(ReservedGate::new(100_000_000, 4, slots).is_err());
        }
        assert!(ReservedGate::new(100_000_000, 4, vec![(0, 4), (10, 1)]).is_ok());
    }
    #[test]
    fn protect_future_and_roll_back() {
        let mut gate = ReservedGate::new(100_000_000, 4, vec![(10, 2), (20, 3)]).unwrap();
        assert_eq!(gate.place(1, 29, 1), Ok(None));
        assert_eq!(gate.place(1, 30, 1), Ok(Some(30)));
        assert_eq!(gate.place(11, 39, 1), Ok(None));
        assert_eq!(gate.place(11, 40, 1), Ok(Some(40)));
    }
    #[test]
    fn no_time_reversal() {
        let mut gate = ReservedGate::new(100_000_000, 4, vec![(0, 1)]).unwrap();
        assert_eq!(gate.place(25, 25, 1), Ok(Some(25)));
        assert_eq!(gate.place(0, 24, 1), Ok(None));
        assert_eq!(gate.place(0, 25, 1), Ok(Some(25)));
        assert_eq!(gate.place(0, 25, 2), Ok(Some(25)));
    }
}
