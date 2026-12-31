//! Local, post-run evaluation only. See ../bounds.md for the clock model.
use super::*;
const SCALE: i128 = 1_000_000;
const ETA: i128 = 2_000;
const LAPS: usize = 8;
const TABLE: &str = include_str!("../slots.csv");
pub(super) fn schedule() -> Vec<Slot> {
    read_slots(TABLE)
}
pub(super) fn captures() -> Vec<Slot> {
    read_slots(include_str!("../captures.csv"))
}
fn read_slots(table: &str) -> Vec<Slot> {
    let mut slots = Vec::new();
    for (segment, hz) in [35, 45, 80].into_iter().enumerate() {
        for lap in 0..LAPS {
            let base = ((segment * LAPS + lap) as u64) * NS;
            let begin = slots.len();
            for row in table.lines().skip(1) {
                let v: Vec<u64> = row.split(',').map(|k| k.parse().unwrap()).collect();
                if v[0] == hz as u64 {
                    slots.push(Slot {
                        shift: v.get(5).copied(),
                        hz,
                        segment,
                        width: 8,
                        group: v[1] as usize,
                        cycle: lap * 90 + v[2] as usize,
                        sample_at: base + v[3],
                        at: base + v[4],
                    });
                }
            }
            assert_eq!(slots.len() - begin, hz);
        }
    }
    slots
}

#[derive(Debug, Copy, Clone)]
struct Event {
    index: usize,
    s: i128,
    u: i128,
    r: i128,
}
type Range = (i128, i128);
fn limits(events: &[Event], ppm: Option<i128>, eta: i128) -> Option<Vec<Range>> {
    if events.iter().any(|e| e.s > e.r) {
        return None;
    }
    let Some(rate) = ppm else {
        return Some(events.iter().map(|e| (e.s * SCALE, e.r * SCALE)).collect());
    };
    let mut ranges: Vec<_> = events
        .iter()
        .map(|e| ((e.s - e.u - eta) * SCALE, (e.r - e.u + eta) * SCALE))
        .collect();
    let mut order: Vec<_> = (0..events.len()).collect();
    order.sort_unstable_by_key(|&i| events[i].u);
    for _ in 0..2 {
        for pair in order.windows(2) {
            let (i, j) = (pair[0], pair[1]);
            let step = (events[i].u - events[j].u).abs() * rate;
            ranges[j].0 = ranges[j].0.max(ranges[i].0 - step);
            ranges[j].1 = ranges[j].1.min(ranges[i].1 + step);
        }
        order.reverse();
    }
    for ((lo, hi), e) in ranges.iter_mut().zip(events) {
        if *lo > *hi {
            return None;
        }
        *lo = (*lo + (e.u - eta) * SCALE).max(e.s * SCALE);
        *hi = (*hi + (e.u + eta) * SCALE).min(e.r * SCALE);
    }
    Some(ranges)
}
fn worst(bits: &[u16]) -> usize {
    let mut n = bits[..90].iter().sum::<u16>();
    let mut best = n;
    for k in 90..bits.len() {
        n = n + bits[k] - bits[k - 90];
        best = best.min(n)
    }
    best as usize
}

pub(super) fn report(
    auth: &Auth,
    start: u64,
    slots: &[Slot],
    times: &[(u64, u64, u64, bool)],
    acks: &[AtomicU64],
    stamps: &[AtomicU64],
    received: &[AtomicU64],
    prepared: &[u64],
) -> Result<()> {
    let mut events = Vec::new();
    for (index, &(_, _, s, accepted)) in times.iter().enumerate() {
        let r = acks[index].load(Ordering::Acquire);
        if accepted && r > 0 {
            let u = stamps[index].load(Ordering::Acquire);
            if u == 0 || s > r {
                return Err("invalid stamps");
            }
            events.push(Event {
                index,
                s: s.into(),
                u: u.into(),
                r: r.into(),
            });
        }
    }
    for rate in [None, Some(0), Some(100), Some(1000)] {
        let ranges = limits(&events, rate, ETA);
        for segment in 0..3 {
            let list: Vec<_> = slots
                .iter()
                .enumerate()
                .filter(|(_, s)| s.segment == segment)
                .collect();
            let sent = list.iter().filter(|(i, _)| times[*i].3).count();
            let seen = list
                .iter()
                .filter(|(i, _)| received[*i].load(Ordering::Acquire) != 0)
                .count();
            let mut row = json!({"role":if auth.who==0{"mac"}else{"win"},"run":auth.run,
       "protocol":if matches!(auth.mode,b'T'|b'Y'){"udp"}else{"quic"},"hz":list[0].1.hz,
       "attempted":list.len(),"sent":sent,"received":seen,"ppm":rate,
       "eta_ns":rate.map(|_|ETA),"feasible":ranges.is_some()});
            let shifted = list[0].1.shift.is_some();
            if shifted {
                row["ready1"] = json!(list
                    .iter()
                    .filter(
                        |(i, s)| prepared[*i] <= start + s.sample_at + s.shift.unwrap() + 1_000_000
                    )
                    .count());
                row["ready_slot"] = json!(list
                    .iter()
                    .filter(|(i, s)| prepared[*i] <= start + s.at)
                    .count());
                row["launch95_ns"] = json!(pct(
                    list.iter()
                        .map(|(i, s)| times[*i].2.saturating_sub(start + s.at))
                        .collect(),
                    95
                ));
            }
            if let Some(bounds) = &ranges {
                let mut low = vec![0; LAPS * 90];
                let mut high = low.clone();
                let mut orig_low = low.clone();
                let mut orig_high = low.clone();
                let mut actual = [0usize; 2];
                let mut ack = 0;
                let mut slot = [0usize; 2];
                let mut tail = [0usize; 2];
                let mut widths = vec![];
                for &(i, s) in &list {
                    if times[i].3 && acks[i].load(Ordering::Acquire) == 0 {
                        high[s.cycle] = 1;
                        orig_high[s.cycle] = 1;
                        actual[1] += 1;
                        slot[1] += 1;
                        tail[1] += 1;
                    }
                }
                for (e, &(lo, hi)) in events.iter().zip(bounds) {
                    let s = slots[e.index];
                    if s.segment != segment {
                        continue;
                    }
                    ack += 1;
                    let nominal = (start + s.sample_at + 8_000_000) as i128 * SCALE;
                    orig_low[s.cycle] = u16::from(hi <= nominal);
                    orig_high[s.cycle] = u16::from(lo <= nominal);
                    let deadline = nominal + s.shift.unwrap_or(0) as i128 * SCALE;
                    low[s.cycle] = u16::from(hi <= deadline);
                    high[s.cycle] = u16::from(lo <= deadline);
                    widths.push(((hi - lo + SCALE - 1) / SCALE) as u64);
                    for (j, t) in [hi, lo].into_iter().enumerate() {
                        actual[j] +=
                            usize::from(t <= (times[e.index].1 + 8_000_000) as i128 * SCALE);
                        slot[j] += usize::from(t <= (start + s.at + 8_000_000) as i128 * SCALE);
                        tail[j] += usize::from(t <= (e.s + 1_000_000) * SCALE);
                    }
                }
                if shifted {
                    row["original8"] =
                        json!([orig_low.iter().sum::<u16>(), orig_high.iter().sum::<u16>()]);
                    row["original_floor90"] = json!([worst(&orig_low), worst(&orig_high)]);
                    row["encode8"] = json!(actual);
                }
                row["ack"] = json!(ack);
                row["sample8"] = json!([low.iter().sum::<u16>(), high.iter().sum::<u16>()]);
                row["floor90"] = json!([worst(&low), worst(&high)]);
                row["slot8"] = json!(slot);
                row["call1"] = json!(tail);
                row["width95_ns"] = json!(pct(widths, 95));
            }
            println!("{row}");
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn event(s: i128, u: i128, r: i128) -> Event {
        Event { index: 0, s, u, r }
    }
    #[test]
    fn shifted_times() {
        let new = captures();
        let old = schedule();
        assert_eq!(new.len(), 1280);
        assert!(new
            .windows(2)
            .all(|w| w[0].at < w[1].sample_at + w[1].shift.unwrap()));
        for (s, b) in new.into_iter().zip(old) {
            assert_eq!(
                (s.hz, s.at, s.group, s.cycle, s.sample_at),
                (b.hz, b.at, b.group, b.cycle, b.sample_at)
            );
            let p = s.sample_at + s.shift.unwrap();
            assert!(p + 1_000_000 <= s.at && s.at + 4768 + 6_039_320 <= p + 8_000_001);
            let f = sample(s, 0);
            assert_eq!(f.seq, sample(b, 0).seq);
            assert_eq!(
                f.micros,
                (1 << 54)
                    + s.group as u64 * 8 * 100_000_000
                    + (p - s.segment as u64 * 8 * NS) / 1000
            );
            assert!(decode(s, &encode(s)));
            assert!(!decode(s, &encode(b)));
        }
    }
    #[test]
    fn unordered_and_equal() {
        let v = [event(201, 100, 240), event(99, 0, 101), event(100, 0, 105)];
        assert_eq!(
            limits(&v, Some(0), 0),
            Some(vec![
                (201 * SCALE, 201 * SCALE),
                (101 * SCALE, 101 * SCALE),
                (101 * SCALE, 101 * SCALE)
            ])
        );
        assert!(limits(&[event(0, 4, 0), event(2, 4, 2)], Some(1000), 0).is_none());
        assert!(limits(&[event(0, 4, 0), event(2, 4, 2)], Some(1000), 1).is_some());
    }
    #[test]
    fn exhaustive_pair() {
        for x in -3..=3 {
            for y in -3..=3 {
                for eta in 0..=1 {
                    let v = [event(10 + x, 10, 11 + x), event(12 + y, 12, 13 + y)];
                    let mut possible = Vec::new();
                    for a in x..=x + 1 {
                        for b in y..=y + 1 {
                            if (a - b).abs() <= 1 + 2 * eta {
                                possible.push([10 + a, 12 + b]);
                            }
                        }
                    }
                    let truth = if possible.is_empty() {
                        None
                    } else {
                        Some(
                            (0..2)
                                .map(|i| {
                                    let it = possible.iter().map(|p| p[i] * SCALE);
                                    (it.clone().min().unwrap(), it.max().unwrap())
                                })
                                .collect(),
                        )
                    };
                    assert_eq!(limits(&v, Some(500_000), eta), truth);
                }
            }
        }
    }
    #[test]
    fn windows_and_poses() {
        let mut hits = vec![1; 720];
        hits[89] = 0;
        hits[90] = 0;
        assert_eq!(worst(&hits), 88);
        let slots = schedule();
        assert_eq!(slots.len(), 1280);
        assert!(slots.windows(2).all(|s| s[0].at < s[1].at));
        for s in slots {
            assert!(s.sample_at + 1_000_000 <= s.at && s.at + 4768 <= s.sample_at + 7_000_000);
            assert!(decode(s, &encode(s)));
        }
    }
}
