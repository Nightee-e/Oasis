//! One calendar replacement on a warm, synchronized service clock.
//! Roster, authorization, content version agreement and clock distribution are
//! external. No per-device list, packet queue or consensus protocol lives here.
use std::sync::Arc;
use crate::shared_calendar::{Calendar, Selection, GROUPS, JOBS, TICKS};

const NONE: u8 = 255;
const WARM: u64 = TICKS as u64 + 62;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Limits {
    pub age: usize, // peak just before the next completion
    pub gap: usize, // time between completions
    pub run: usize, // number of consecutive omitted generations
}

#[derive(Clone, Copy)]
struct Event {
    nominal: usize,
    tick: usize,
}

impl Event {
    fn later(self, cycles: usize) -> Self {
        Self {nominal: self.nominal + cycles * TICKS, tick: self.tick + cycles * TICKS}
    }
}

fn pair(a: Event, b: Event) -> Option<Limits> {
    if a.nominal >= b.nominal {return None;}
    Some(Limits {
        age: b.tick + 10 - a.nominal,
        gap: b.tick - a.tick,
        run: (b.nominal - a.nominal) / 100 - 1,
    })
}

fn events(waits: &[u8], g: usize, phase: u8) -> Vec<Event> {
    let mut list = Vec::with_capacity(90);
    for (j, &w) in waits[g..].iter().step_by(GROUPS).enumerate() {
        if w == NONE {continue;}
        let nominal = 100 * j + usize::from(phase);
        list.push(Event {nominal, tick: nominal + usize::from(w)});
    }
    list
}

pub struct Version<'a> {
    revision: u64,
    roster: u64,
    slots: &'a [u8],
    phases: &'a [u8],
    bounds: &'a [u8],
    table: Calendar<'a>,
}

impl<'a> Version<'a> {
    pub fn load(revision: u64, roster: u64, data: &'a [u8], slots: &'a [u8],
                phases: &'a [u8], bounds: &'a [u8]) -> Result<Self, &'static str> {
        let table = Calendar::new(data, phases, slots, bounds)?;
        Ok(Self {revision, roster, slots, phases, bounds, table})
    }
}

// Each interval is [start, start+length), modulo one second.
struct Count(Vec<i32>);

impl Count {
    fn new() -> Self {Self(vec![0; TICKS + 1])}
    fn mark(&mut self, start: usize, length: usize) {
        if length == 0 {return;}
        debug_assert!(length <= TICKS);
        let i = start % TICKS;
        let j = i + length;
        self.0[i] += 1;
        self.0[j.min(TICKS)] -= 1;
        if j > TICKS {
            self.0[0] += 1;
            self.0[j - TICKS] -= 1;
        }
    }
    fn apply(self, result: &mut [u8], bit: u8) {
        let mut n = 0;
        for (v, delta) in result.iter_mut().zip(self.0) {
            n += delta;
            if n > 0 {*v |= bit;}
        }
    }
}

pub const MISMATCH: u8 = 1;
pub const TOO_EARLY: u8 = 2;
pub const AGE: u8 = 4;
pub const GAP: u8 = 8;
pub const RUN: u8 = 16;
pub const FLOOR: u8 = 32;
pub const POSITION: u8 = 64;

// For cut k (first nominal generation owned by the new version), any
// 90-generation window straddling k starts at some h in [k-90,k].
// Its count equals total_new + prefix[k] - prefix[h], prefix on old-new.
fn rolling(a: &[u8], b: &[u8], g: usize) -> (usize, [usize; 90]) {
    let mut prefix = [0i32; 91];
    let mut total = 0i32;
    for j in 0..90 {
        let i = j * GROUPS + g;
        let now = i32::from(b[i] != NONE);
        prefix[j + 1] = prefix[j] + i32::from(a[i] != NONE) - now;
        total += now;
    }
    let mut suffix = [0i32; 91];
    suffix[90] = prefix[90];
    for j in (0..90).rev() {
        suffix[j] = suffix[j + 1].max(prefix[j]);
    }
    let mut seen = 0;
    let mut worst = [0; 90];
    for k in 0..90 {
        seen = seen.max(prefix[k]);
        let high = seen.max(suffix[k] - prefix[90]);
        worst[k] = (total + prefix[k] - high) as usize;
    }
    (total.min(total + prefix[90]) as usize, worst)
}

struct Review {
    bad: Vec<u8>,
    same: Vec<u16>,
    left: Vec<u16>,
    limits: Limits,
    floor: usize,
}

fn record(waits: &mut [u8], tick: u64, selection: Option<Selection>) {
    if let Some(s) = selection {
        let i = s.nominal as usize / 100 % 90 * GROUPS + usize::from(s.group);
        waits[i] = (tick - s.nominal) as u8;
    }
}

fn review(old: &Version, new: &Version) -> Result<Review, &'static str> {
    if old.roster != new.roster || old.slots != new.slots || old.phases != new.phases {
        return Err("different roster, phases or slots");
    }
    if new.revision <= old.revision {return Err("non-increasing revision");}
    let mut a = vec![NONE; JOBS];
    let mut b = vec![NONE; JOBS];
    let mut equal = vec![true; TICKS];
    let mut position = Count::new();
    for (t, &n) in old.slots.iter().enumerate() {
        let tick = (t + TICKS) as u64;
        for k in 0..n {
            let x = old.table.get(tick, k);
            let y = new.table.get(tick, k);
            record(&mut a, tick, x);
            record(&mut b, tick, y);
            equal[t] &= x == y;
            if x != y {
                // For cut c, an appointment after c with nominal r < c
                // must also occupy this exact subslot in the other version.
                for s in [x, y].into_iter().flatten() {
                    position.mark(s.nominal as usize + 1, (tick - s.nominal) as usize);
                }
            }
        }
    }
    let mut same = vec![0u16; TICKS];
    let mut span = 0;
    for i in (0..2 * TICKS).rev() {
        let t = i % TICKS;
        span = if equal[t] {(span + 1).min(TICKS)} else {0};
        same[t] = span as u16;
    }
    let mut left = vec![0u16; TICKS];
    span = 0;
    for i in 0..2 * TICKS {
        let t = i % TICKS;
        span = if equal[t] {(span + 1).min(TICKS)} else {0};
        left[(t + 1) % TICKS] = span as u16;
    }
    let mut mismatch = Count::new();
    let mut early = Count::new();
    for i in 0..JOBS {
        let r = i / GROUPS * 100 + usize::from(old.phases[i % GROUPS]);
        let x = if a[i] == NONE {0} else {a[i] as usize};
        let y = if b[i] == NONE {0} else {b[i] as usize};
        mismatch.mark(r + 1 + x.min(y), x.abs_diff(y));
        if b[i] < old.bounds[i] {
            early.mark(r + 1, x.min(y));
        }
    }
    let mut floor = 90;
    let mut limits = Limits::default();
    for (g, &phase) in new.phases.iter().enumerate() {
        let (bound, _) = rolling(&a, &b, g);
        floor = floor.min(bound);
        let list = events(&b, g, phase);
        if list.is_empty() {return Err("new group without service");}
        let mut p = *list.last().unwrap();
        for e in list {
            let q = e.later(1);
            let m = pair(p, q).unwrap();
            limits.age = limits.age.max(m.age);
            limits.gap = limits.gap.max(m.gap);
            limits.run = limits.run.max(m.run);
            p = q;
        }
    }
    // Between two old service ticks the last old job is fixed. Split at new
    // service ticks to keep the first new job fixed as well.
    let mut low = Count::new();
    let (mut age, mut gap, mut run) = (Count::new(), Count::new(), Count::new());
    for (g, &phase) in old.phases.iter().enumerate() {
        let (_, minima) = rolling(&a, &b, g);
        for (k, n) in minima.into_iter().enumerate() {
            if n < floor {
                low.mark(TICKS + k * 100 + usize::from(phase) - 99, 100);
            }
        }
        let before = events(&a, g, phase);
        if before.is_empty() {return Err("old group without service");}
        let after = events(&b, g, phase);
        let next = |j: usize| after[j % after.len()].later(j / after.len());
        let mut j = 0;
        for k in 0..before.len() {
            let p = before[k].later(1);
            let end = before[(k + 1) % before.len()].later(1 + (k + 1) / before.len()).tick;
            let mut c = p.tick + 1;
            while c <= end {
                while next(j).tick < c {j += 1;}
                let q = next(j);
                let len = end.min(q.tick) + 1 - c;
                if let Some(m) = pair(p, q) {
                    if m.age > limits.age {age.mark(c, len);}
                    if m.gap > limits.gap {gap.mark(c, len);}
                    if m.run > limits.run {run.mark(c, len);}
                } else {
                    mismatch.mark(c, len);
                }
                c += len;
            }
        }
    }
    let mut bad = vec![0; TICKS];
    for (counts, flag) in [(mismatch, MISMATCH), (early, TOO_EARLY), (age, AGE),
                           (gap, GAP), (run, RUN), (low, FLOOR), (position, POSITION)] {
        counts.apply(&mut bad, flag);
    }
    Ok(Review {bad, same, left, limits, floor})
}

pub struct Change<'a> {
    old: Arc<Version<'a>>,
    new: Arc<Version<'a>>,
    review: Review,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Delivery {
    pub job: Selection,
    /// Use the version at the nominal release, even if its service is later.
    pub revision: u64,
}

pub struct Active<'c, 'a> {
    change: &'c Change<'a>,
    cut: u64,
    activation: u64,
}

impl<'a> Change<'a> {
    pub fn prepare(old: Version<'a>, new: Version<'a>) -> Result<Self, &'static str> {
        Self::shared(Arc::new(old), Arc::new(new))
    }
    fn shared(old: Arc<Version<'a>>, new: Arc<Version<'a>>) -> Result<Self, &'static str> {
        Ok(Self {review: review(&old, &new)?, old, new})
    }

    pub fn floor(&self) -> usize {self.review.floor}
    pub fn limits(&self) -> Limits {self.review.limits}
    pub fn failures(&self, tick: u64) -> u8 {
        self.review.bad[(tick % TICKS as u64) as usize]
    }
    /// Consecutive identical service rows, capped at one period.
    pub fn slack(&self, tick: u64) -> u16 {
        self.review.same[(tick % TICKS as u64) as usize]
    }
    pub fn lead(&self, tick: u64) -> u16 {
        self.review.left[(tick % TICKS as u64) as usize]
    }
    /// Find an agreed nominal cut, allowing up to 'spread' ticks until all
    /// ports have activated. The caller must arrange agreement in advance.
    pub fn earliest(&self, first: u64, spread: u16) -> Option<u64> {
        let start = first.max(WARM);
        for step in 0..TICKS as u64 {
            let c = start.checked_add(step)?;
            if self.failures(c) == 0 && self.slack(c) >= spread {
                c.checked_add(u64::from(spread))?;
                return Some(c);
            }
        }
        None
    }

    /// Reject missed grants instead of silently substituting a different cut.
    pub fn arm(&self, cut: u64, spread: u16, activation: u64)
        -> Result<Active<'_, 'a>, &'static str> {
        self.arm_window(cut, 0, spread, activation)
    }

    pub fn arm_window(&self, cut: u64, before: u16, after: u16, activation: u64)
        -> Result<Active<'_, 'a>, &'static str> {
        let first = cut.checked_sub(u64::from(before)).ok_or("clock underflow")?;
        let last = cut.checked_add(u64::from(after)).ok_or("clock overflow")?;
        if first < WARM || self.failures(cut) != 0 || self.slack(cut) < after ||
           self.lead(cut) < before {
            return Err("unsafe cut");
        }
        if activation < first || activation > last {return Err("activation outside grant");}
        Ok(Active {change: self, cut, activation})
    }
}

impl Active<'_, '_> {
    /// Pure lookup. Only a caller with a matching roster, authorized payload
    /// and valid service clock may actually send the returned job.
    pub fn get(&self, tick: u64, subslot: u8) -> Option<Delivery> {
        let c = self.change;
        let version = if tick < self.activation {&c.old} else {&c.new};
        let job = version.table.get(tick, subslot)?;
        let revision = if job.nominal < self.cut {c.old.revision} else {c.new.revision};
        Some(Delivery {job, revision})
    }
}

/// A bridge lasts exactly one period on the nominal clock. Both preparations
/// refer to the same validated table. Do not compose two independent grants.
pub struct Bridge<'a> {
    entry: Change<'a>,
    exit: Change<'a>,
}

pub struct Crossing<'c, 'a> {
    first: Active<'c, 'a>,
    second: Active<'c, 'a>,
}

impl<'a> Bridge<'a> {
    pub fn legs(&self) -> (&Change<'a>, &Change<'a>) {(&self.entry, &self.exit)}
    pub fn prepare(old: Version<'a>, middle: Version<'a>, new: Version<'a>)
        -> Result<Self, &'static str> {
        let mid = Arc::new(middle);
        Ok(Self {
            entry: Change::shared(Arc::new(old), mid.clone())?,
            exit: Change::shared(mid, Arc::new(new))?,
        })
    }
    pub fn arm(&self, cut: u64, spread: u16, first: u64, second: u64)
        -> Result<Crossing<'_, 'a>, &'static str> {
        if usize::from(spread) >= TICKS {return Err("overlapping activation windows");}
        let end = cut.checked_add(TICKS as u64).ok_or("clock overflow")?;
        let first = self.entry.arm(cut, spread, first)?;
        let second = self.exit.arm(end, spread, second)?;
        Ok(Crossing {first, second})
    }
}

impl Crossing<'_, '_> {
    pub fn get(&self, tick: u64, subslot: u8) -> Option<Delivery> {
        if tick < self.second.cut {self.first.get(tick, subslot)}
        else {self.second.get(tick, subslot)}
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pack(w: &[(usize,u16)]) -> Vec<u8> {
        let mut data = vec![255; crate::shared_calendar::LEN];
        let n = data.len();
        data[n-1] = 15;
        for &(index,group) in w {
            for j in 0..11 {
                let p = index*11 + j;
                if group & (1<<j) == 0 {data[p/8] &= !(1<<(p%8));}
            }
        }
        data
    }

    #[test]
    fn one_missed_delivery_in_each_period_can_be_two_in_one_window() {
        let mut x = vec![0u8; JOBS];
        let mut y = x.clone();
        x[89*GROUPS] = NONE;
        y[0] = NONE;
        let (floor, bounds) = rolling(&x, &y, 0);
        assert_eq!(floor,89);
        assert_eq!(bounds[0],88);
        assert_eq!(bounds[1],89);
        assert_eq!(bounds[89],89);
        assert_eq!(rolling(&y,&x,0).1[0],89);
    }

    #[test]
    fn wrap_counts_include_the_last_eligible_cut() {
        let mut count = Count::new();
        count.mark(TICKS-2, 3);
        count.mark(0,0);
        let mut result = vec![0u8; TICKS];
        count.apply(&mut result, 1);
        assert_eq!(result.iter().filter(|&&n|n!=0).count(),3);
        assert_eq!(result[0],1);
        assert_eq!(result[1],0);
        assert_eq!(result[TICKS-1],1);
    }

    #[test]
    fn reject_roster_change_replay_and_empty_group() {
        let slots: Vec<_> = (0..TICKS).map(|t|12+(t%2) as u8).collect();
        let phase = vec![0;GROUPS];
        let data = pack(&[]);
        let lag = vec![0;JOBS];
        let v = |rev,r| Version::load(rev,r,&data,&slots,&phase,&lag).unwrap();
        assert!(matches!(Change::prepare(v(2,0),v(1,0)), Err("non-increasing revision")));
        assert!(matches!(Change::prepare(v(1,0),v(2,1)), Err("different roster, phases or slots")));
        assert!(matches!(Change::prepare(v(1,0),v(2,0)), Err("new group without service")));
    }

    #[test]
    fn guard_cut_time_and_nominal_owner_even_when_all_slots_match() {
        let slots: Vec<_> = (0..TICKS).map(|t|12+(t%2) as u8).collect();
        let phase = (0..GROUPS).map(|g|((g*2/25+99)%100) as u8).collect::<Vec<_>>();
        let assignments = (0..JOBS).map(|i|(i,(i%GROUPS) as u16)).collect::<Vec<_>>();
        let data = pack(&assignments);
        let lag = vec![0;JOBS];
        let v = |rev| Version::load(rev,1,&data,&slots,&phase,&lag).unwrap();
        let change = Change::prepare(v(1),v(2)).unwrap();
        let cut = 2*TICKS as u64;
        assert_eq!(change.earliest(cut,9),Some(cut));
        assert!(change.arm(0,0,0).is_err());
        assert!(change.arm(cut,9,cut+10).is_err());
        assert!(change.arm(u64::MAX,1,u64::MAX).is_err());
        let armed = change.arm(cut,9,cut+8).unwrap();
        assert_eq!(armed.get(cut,0).unwrap().revision,1);
        assert_eq!(armed.get(cut+2,0).unwrap().revision,2);
        assert_eq!(armed.get(cut,255),None);
    }
}
