//! Two logical stage lanes and simultaneous poses on one QUIC connection.
use super::*;
const MS: u64 = 1_000_000;
const STRIDE: u64 = 9 * NS;

// Byte-nanoseconds avoid rounding down each refill. One bucket per local endpoint.
#[derive(Debug)]
pub(super) struct Bucket {
    rate: u64,
    tokens: u64,
    last: Instant,
    pub ready: Instant,
}
impl Bucket {
    pub fn new(rate: u64) -> Self {
        let now = Instant::now();
        Self {
            rate,
            tokens: 2048 * NS,
            last: now,
            ready: now,
        }
    }
    pub fn allow(&mut self, now: Instant, size: u64) -> bool {
        let ns = now.duration_since(self.last).as_nanos().min(NS as u128) as u64;
        self.last = now;
        self.tokens = (self.tokens + ns * self.rate).min(2048 * NS);
        let need = (size * NS).saturating_sub(self.tokens);
        self.ready = now + Duration::from_nanos(need.div_ceil(self.rate));
        need == 0
    }
    pub fn debit(&mut self, size: u64) {
        self.tokens -= size * NS;
    }
}

pub(super) fn rate(run: u8) -> u64 {
    match run {
        8 | 11 => 56 * 1024,
        9 | 10 => 28 * 1024,
        _ => unreachable!(),
    }
}
fn case(run: u8, k: usize) -> (bool, bool) {
    [(false, false), (true, false), (true, true), (false, true)][if run < 10 { k } else { 3 - k }]
}
struct Job {
    k: usize,
    at: u64,
    g: usize,
    lane: usize,
    pose: Option<Slot>,
}
fn schedule(run: u8) -> Vec<Job> {
    let slots = bounds::schedule();
    let mut jobs = Vec::new();
    for k in 0..4 {
        let (dual, cut) = case(run, k);
        let base = k as u64 * STRIDE;
        for &s in slots.iter().filter(|s| s.hz == 35 && s.cycle < 360) {
            jobs.push(Job {
                k,
                at: base + s.at,
                g: 0,
                lane: 0,
                pose: Some(s),
            });
        }
        for j in 0..if dual { 320 } else { 200 } {
            let lane = j % 2;
            let (ms, g) = if dual {
                (25 * (j / 2), j / 2)
            } else {
                (20 * j, 4 * j / 5)
            };
            if cut && (1500..2500).contains(&ms) && lane == usize::from(run >= 10) {
                continue;
            }
            jobs.push(Job {
                k,
                at: base + ms as u64 * MS,
                g,
                lane,
                pose: None,
            });
        }
    }
    jobs.sort_by_key(|j| j.at);
    jobs
}
fn payload(j: &Job) -> Vec<u8> {
    match j.pose {
        Some(s) => encode(s),
        None => [j.g as u8, j.lane as u8].repeat(80),
    }
}
fn valid(j: &Job, p: &[u8]) -> bool {
    match j.pose {
        Some(s) => decode(s, p),
        None => p == payload(j),
    }
}

pub(super) fn run(ch: &dyn Channel, auth: &Auth) -> Result<()> {
    run_jobs(ch, auth, &schedule(auth.run))
}

#[cfg(test)]
pub(super) fn isolated(ch: &dyn Channel, auth: &Auth, pose: bool) -> Result<()> {
    let mut jobs = schedule(auth.run);
    jobs.retain(|job| job.pose.is_some() == pose);
    assert_eq!(jobs.len(), if pose { 560 } else { 975 });
    run_jobs(ch, auth, &jobs)
}

fn run_jobs(ch: &dyn Channel, auth: &Auth, jobs: &[Job]) -> Result<()> {
    let base = Instant::now();
    let ready = AtomicBool::new(false);
    let done = AtomicBool::new(false);
    let mut sent = vec![false; jobs.len()];
    let mut received = vec![0u64; jobs.len()];
    let mut acks = vec![0u64; jobs.len()];
    let mut wire = [[0u64; 3]; 4];
    let start = thread::scope(|scope| {
        scope.spawn(|| {
            let mut buf = [0; 1024];
            while !done.load(Ordering::Acquire) {
                let Some(n) = ch.recv(&mut buf) else { continue };
                let Some((kind, i, p)) = auth.read(&buf[..n]) else {
                    continue;
                };
                if i >= jobs.len() {
                    continue;
                }
                match kind {
                    b'H' if p.is_empty() => {
                        ch.send(&auth.seal(b'R', 0, &[]));
                    }
                    b'R' if p.is_empty() => ready.store(true, Ordering::Release),
                    b'D' if received[i] == 0 && valid(&jobs[i], p) => {
                        received[i] = elapsed(base);
                        ch.send(&auth.seal(b'A', i, &[]));
                    }
                    b'A' if p.is_empty() && acks[i] == 0 => acks[i] = elapsed(base),
                    _ => {}
                }
            }
        });
        for _ in 0..80 {
            if ready.load(Ordering::Acquire) {
                break;
            }
            ch.send(&auth.seal(b'H', 0, &[]));
            thread::sleep(Duration::from_millis(50));
        }
        if !ready.load(Ordering::Acquire) {
            done.store(true, Ordering::Release);
            return Err("no shaped handshake");
        }
        let start = elapsed(base) + NS;
        for (k, b) in wire.iter_mut().enumerate() {
            let first = start + k as u64 * STRIDE;
            wait_until(base, first);
            b[0] = ch.wire();
            for (i, j) in jobs.iter().enumerate().filter(|(_, j)| j.k == k) {
                wait_until(base, start + j.at);
                sent[i] = ch.send(&auth.seal(b'D', i, &payload(j)));
            }
            wait_until(base, first + 4 * NS);
            b[1] = ch.wire();
            wait_until(base, first + STRIDE);
            b[2] = ch.wire();
        }
        done.store(true, Ordering::Release);
        Ok(start)
    })?;
    for (k, b) in wire.iter().enumerate() {
        let (dual, cut) = case(auth.run, k);
        let origin = start + k as u64 * STRIDE;
        let mut seen = [false; 160];
        let mut timely = [false; 160];
        let mut fresh = vec![];
        let mut pose8 = 0;
        let mut pose_ack = 0;
        let mut pose_seen = 0;
        let mut attempts = 0;
        let mut accepted = 0;
        let mut copies = 0;
        let mut stage_ack = 0;
        let mut slowest = 0;
        for (i, j) in jobs.iter().enumerate().filter(|(_, j)| j.k == k) {
            attempts += 1;
            accepted += usize::from(sent[i]);
            let ack = acks[i];
            if ack > 0 {
                slowest = slowest.max(ack.saturating_sub(start + j.at))
            }
            if j.pose.is_some() {
                pose_ack += usize::from(ack > 0);
                pose_seen += usize::from(received[i] > 0);
                pose8 += usize::from(ack > 0 && ack <= start + j.at + 8 * MS);
            } else {
                stage_ack += usize::from(ack > 0);
                if received[i] > 0 {
                    copies += 1;
                    seen[j.g] = true;
                    fresh.push((received[i], j.g));
                }
                if ack > 0 && ack <= origin + (25 * j.g as u64 + 50) * MS {
                    timely[j.g] = true
                }
            }
        }
        fresh.sort_unstable();
        let mut newest = None;
        let mut shown = vec![];
        for (t, g) in fresh {
            if newest.is_none_or(|prev| g > prev) {
                newest = Some(g);
                shown.push(t);
            }
        }
        let count = |a: &[bool]| a.iter().filter(|v| **v).count();
        println!(
            "{}",
            json!({"role":if auth.who==0{"mac"}else{"win"},"run":auth.run,
          "segment":k,"mode":if dual{"D"}else{"T"},"cut":cut,"kib":rate(auth.run)/1024,
          "attempted":attempts,"accepted":accepted,"copies":copies,"unique":count(&seen),
          "stage_ack":stage_ack,"ack50":count(&timely),"pose_seen":pose_seen,
          "pose_ack":pose_ack,"pose_ack8":pose8,"max_ack_ns":slowest,
          "shown":shown.len(),"gap_ns":shown.windows(2).map(|w|w[1]-w[0]).max(),
          "active_bytes":b[1]-b[0],"drain_bytes":b[2]-b[1]})
        );
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn token_bucket() {
        let now = Instant::now();
        let mut b = Bucket::new(28 * 1024);
        let begin = now + Duration::from_millis(1);
        assert!(b.allow(begin, 2048));
        b.debit(2048);
        assert!(!b.allow(begin, 28));
        assert_eq!(b.ready, begin + Duration::from_nanos(976563));
        assert!(!b.allow(begin + Duration::from_nanos(976562), 28));
        assert!(b.allow(begin + Duration::from_nanos(976563), 28));
        b.debit(28);
        assert!(b.allow(begin + Duration::from_secs(2), 2048));
        b.debit(2048);
        assert!(!b.allow(begin + Duration::from_secs(2), 1));
    }

    #[test]
    fn scheduled_counts() {
        for id in 8..=11 {
            let jobs = schedule(id);
            assert!(jobs.windows(2).all(|v| v[0].at <= v[1].at));
            for k in 0..4 {
                let (dual, cut) = case(id, k);
                let list: Vec<_> = jobs.iter().filter(|j| j.k == k).collect();
                assert_eq!(list.iter().filter(|j| j.pose.is_some()).count(), 140);
                let mut seen = [false; 160];
                for j in &list {
                    assert!(valid(j, &payload(j)));
                    if j.pose.is_none() {
                        seen[j.g] = true;
                    }
                }
                let copies = if dual {
                    320 - 40 * cut as usize
                } else {
                    200 - 25 * cut as usize
                };
                assert_eq!(list.len(), 140 + copies);
                assert_eq!(
                    seen.iter().filter(|x| **x).count(),
                    if !dual && cut { 145 } else { 160 }
                );
            }
        }
    }
}
