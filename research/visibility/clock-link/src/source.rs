//! D handoff with a real upstream hop on each direction of the stage.
use super::*;
use ring::rand::{SecureRandom, SystemRandom};
use std::sync::{Arc, Mutex};

const A: usize = 0;
const B: usize = 1;
const C: usize = 2;
const S: usize = 6;
const ROUTES: [[usize; 2]; 5] = [[S, A], [S, B], [A, B], [A, C], [B, C]];
const FRIENDS: [[usize; 2]; 4] = [EDGES[0], EDGES[1], EDGES[2], [S, 7]];
const TICK: u64 = 25 * MS;
const CUT: u64 = 88 * TICK;

// Bits 0 and 1 mark independent copies. Only the cross-region links carry both.
fn lanes(via: bool, g: usize) -> [u8; 5] {
    match g {
        0..80 => [1, 0, 0, 3, 0],
        80..96 if via => [1, 0, 1, 1, 2],
        80..96 => [1, 1, 0, 1, 2],
        _ => [0, 1, 0, 0, 3],
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Fault {
    None,
    Edge,
    Revoke,
    Down,
}

impl Fault {
    fn closed(self, e: usize) -> bool {
        match self {
            Self::Edge => e == 3,
            Self::Down => ROUTES[e].contains(&A),
            _ => false,
        }
    }
    // Local grant at application dispatch. QUIC may still drain earlier sends.
    fn permits(self, from: usize, e: usize, ns: u64) -> bool {
        if self == Self::Revoke && from == A && ns >= CUT {
            return false;
        }
        let active = match e {
            0 | 3 => 0..96,
            1 | 4 => 80..161,
            2 => 80..96,
            _ => unreachable!(),
        };
        active.contains(&(ns / TICK))
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Change {
    Fixed,
    Exclusive,
    Notice(usize, bool),
    Peer,
    Repair,
    Rotate(usize, &'static str, usize),
}

fn rotations() -> Vec<Change> {
    include_str!("../../../../analysis/source-rotation.csv")
        .lines()
        .skip(1)
        .map(|row| {
            let mut values = row.split(',');
            Change::Rotate(
                values.next().unwrap().parse().unwrap(),
                values.next().unwrap(),
                values.next().unwrap().parse().unwrap(),
            )
        })
        .collect()
}

impl Change {
    fn cut(self) -> u64 {
        match self {
            Self::Rotate(f, _, _) => f as u64 * TICK,
            _ => CUT,
        }
    }
    fn notice(self) -> Option<usize> {
        match self {
            Self::Rotate(f, _, _) => Some(f + 4),
            Self::Notice(t, _) => Some(t),
            _ => None,
        }
    }
    fn masks(self, via: bool, g: usize, observed: u64) -> [u8; 5] {
        if !(80..96).contains(&g) {
            return lanes(via, g);
        }
        let promoted = [0, 1, 0, 1, 2];
        match self {
            Self::Exclusive => [0, 1, 0, 0, 3],
            Self::Rotate(_, targets, _) => match targets.as_bytes()[g - 80] {
                b'A' => [1, 0, 0, 1, 2],
                b'B' => promoted,
                _ => unreachable!(),
            },
            Self::Notice(at, _) if g >= at => promoted,
            Self::Peer | Self::Repair if observed > 0 => promoted,
            _ => lanes(via, g),
        }
    }
    fn replay(self, g: usize, now: u64) -> bool {
        if now >= (g as u64 + 2) * TICK {
            return false;
        }
        match self {
            Self::Notice(at, true) => g >= 88 && g + 1 == at,
            Self::Repair => (80..96).contains(&g),
            Self::Rotate(_, _, prior) => prior > 0 && g == prior,
            _ => false,
        }
    }
    fn remote(self) -> bool {
        matches!(self, Self::Peer | Self::Repair)
    }
}

#[derive(Default)]
struct Standby {
    observed: u64,
    pending: Option<(usize, Vec<u8>)>,
}

impl Standby {
    fn keep(&mut self, g: usize, p: &[u8]) {
        if self.observed == 0 && self.pending.as_ref().is_none_or(|(prev, _)| g > *prev) {
            self.pending = Some((g, p.to_vec()));
        }
    }
    fn promote(&mut self, now: u64) -> Option<(usize, Vec<u8>)> {
        self.observed = now;
        self.pending.take()
    }
}

#[test]
fn rotation_cannot_observe_outage_early() {
    let cases = rotations();
    assert_eq!(cases.len(), 13);
    for (k, change) in cases.into_iter().enumerate() {
        let f = k + 80;
        assert_eq!(change.cut(), f as u64 * TICK);
        for g in 80..96 {
            let m = change.masks(true, g, 0);
            assert_eq!(m[0], u8::from(g < f + 4 && g % 2 == 0));
            assert_eq!(m[0] + m[1], 1);
            assert_eq!(m[2], 0);
        }
        assert_eq!(change.replay(f + 3, (f + 4) as u64 * TICK), f % 2 == 1);
        assert_eq!(change.masks(true, 96, 0), [0, 1, 0, 0, 3]);
    }
}

#[test]
fn keep_only_latest_pending_generation() {
    let mut last = Standby::default();
    last.keep(87, &[1]);
    last.keep(88, &[2]);
    last.keep(86, &[3]);
    assert_eq!(last.promote(CUT + 100), Some((88, vec![2])));
    last.keep(89, &[4]);
    assert_eq!(last.pending, None);
    assert!(Change::Repair.replay(87, 89 * TICK - 1));
    assert!(!Change::Repair.replay(87, 89 * TICK));
    assert!(!Change::Repair.replay(79, 80 * TICK));
}

#[test]
fn promotion_preserves_the_generation_deadline() {
    assert_eq!(Change::Exclusive.masks(true, 80, 0), [0, 1, 0, 0, 3]);
    let after = Change::Notice(92, true);
    assert_eq!(after.masks(true, 91, 0), [1, 0, 1, 1, 2]);
    assert_eq!(after.masks(true, 92, 0), [0, 1, 0, 1, 2]);
    assert_eq!(Change::Peer.masks(true, 88, 0), [1, 0, 1, 1, 2]);
    assert_eq!(Change::Peer.masks(true, 88, CUT + 1), [0, 1, 0, 1, 2]);
    assert!(after.replay(91, 93 * TICK - 1));
    assert!(!after.replay(91, 93 * TICK));
    assert!(!after.replay(90, 92 * TICK));
    assert!(!Change::Notice(89, false).replay(88, 89 * TICK));
}

#[test]
fn path_counts_and_authorization() {
    for via in [false, true] {
        let mut counts = [0; 5];
        for g in 0..160 {
            for (e, mask) in lanes(via, g).into_iter().enumerate() {
                counts[e] += mask.count_ones();
            }
        }
        assert_eq!(
            counts,
            if via {
                [96, 64, 16, 176, 144]
            } else {
                [96, 80, 0, 176, 144]
            }
        );
    }
    assert!(Fault::Revoke.permits(A, 3, CUT - 1));
    assert!(!Fault::Revoke.permits(A, 2, CUT));
    assert!(!Fault::Revoke.permits(A, 0, CUT));
    assert!(Fault::Revoke.permits(B, 4, CUT));
    assert!(!Fault::Edge.closed(2));
    assert!(Fault::Edge.closed(3));
    assert!(Fault::Down.closed(0) && Fault::Down.closed(2) && Fault::Down.closed(3));
    assert!(!Fault::Down.closed(1) && !Fault::Down.closed(4));
    assert!(!Fault::None.permits(A, 3, 96 * TICK));
    assert!(!Fault::None.permits(B, 4, 80 * TICK - 1));
}

// Each relay accepts one authenticated payload per direction and generation.
// Receipts and the random originals meet only after the run, for validation.
type Link = [(quinn::Endpoint, quinn::Connection); 2];
type Inbox = Mutex<Vec<Option<Vec<u8>>>>;
// Link, direction, copy index, admission time in ns, outcome.
type Attempt = (usize, usize, usize, u64, &'static str);
struct Stage {
    links: Vec<Link>,
    auth: [[Auth; 2]; 5],
    start: Instant,
    via: bool,
    fault: Fault,
    change: Change,
    standby: [Mutex<Standby>; 2],
    inbox: [[Inbox; 2]; 8],
    attempts: Mutex<Vec<Attempt>>,
}

impl Stage {
    fn retry(&self, dir: usize, g: usize, body: &[u8]) {
        let i = 2 * g;
        let data = self.auth[1][dir].seal(b'D', i, body);
        let at = elapsed(self.start);
        if self.change.replay(g, at) && self.fault.permits(ROUTES[1][dir], 1, at) {
            self.links[1][dir].1.send_datagram(data.into()).unwrap();
            self.attempts
                .lock()
                .unwrap()
                .push((1, dir, i, at, "queued"));
        }
    }

    fn push(&self, node: usize, dir: usize, g: usize, body: &[u8]) {
        let observed = if node == ROUTES[1][dir] && self.change.remote() {
            let mut state = self.standby[dir].lock().unwrap();
            if self.change == Change::Repair && (80..96).contains(&g) {
                state.keep(g, body);
            }
            state.observed
        } else {
            0
        };
        for (e, mask) in self
            .change
            .masks(self.via, g, observed)
            .into_iter()
            .enumerate()
        {
            if ROUTES[e][dir] != node {
                continue;
            }
            for lane in 0..2 {
                if mask & (1 << lane) == 0 {
                    continue;
                }
                let i = 2 * g + lane;
                let data = self.auth[e][dir].seal(b'D', i, body);
                let at = elapsed(self.start);
                let status = if !self.fault.permits(node, e, at) {
                    "denied"
                } else if !self.change.remote() && self.fault.closed(e) && at >= self.change.cut() {
                    "closed"
                } else {
                    match self.links[e][dir].1.send_datagram(data.into()) {
                        Ok(()) => "queued",
                        Err(_)
                            if self.fault.closed(e) && elapsed(self.start) >= self.change.cut() =>
                        {
                            "closed"
                        }
                        Err(err) => panic!("{err}"),
                    }
                };
                self.attempts.lock().unwrap().push((e, dir, i, at, status));
            }
        }
    }

    async fn read(self: Arc<Self>, e: usize, side: usize) -> Value {
        let dir = 1 - side;
        let here = ROUTES[e][side];
        let conn = &self.links[e][side].1;
        let auth = &self.auth[e][side];
        let deadline = (self.start + Duration::from_millis(6500)).into();
        let mut received = Vec::new();
        let mut acks = Vec::new();
        while let Ok(msg) = tokio::time::timeout_at(deadline, conn.read_datagram()).await {
            let Ok(msg) = msg else {
                assert!(self.fault.closed(e) && elapsed(self.start) >= self.change.cut());
                if self.change.remote() && matches!((e, side), (0, 0) | (2, 1)) {
                    // Only the surviving S or B can observe the remote close.
                    assert!(matches!(
                        conn.closed().await,
                        quinn::ConnectionError::ApplicationClosed(_)
                    ));
                    let pending = self.standby[side]
                        .lock()
                        .unwrap()
                        .promote(elapsed(self.start));
                    if let Some((g, body)) = pending {
                        self.retry(side, g, &body);
                    }
                }
                break;
            };
            let (kind, i, p) = auth.read(&msg).unwrap();
            let g = i / 2;
            let expected = self.change.masks(self.via, g, 0)[e];
            let alternate = match self.change {
                Change::Peer | Change::Repair if (80..96).contains(&g) => {
                    self.change.masks(true, g, 1)[e]
                }
                Change::Notice(t, true) if g + 1 == t && e == 1 => 1,
                Change::Rotate(_, _, prior) if prior > 0 && g == prior && e == 1 => 1,
                _ => 0,
            };
            assert!(g < 160 && (expected | alternate) & (1 << (i % 2)) != 0);
            let at = elapsed(self.start);
            if kind == b'A' && p.is_empty() {
                acks.push((i, at));
                continue;
            }
            assert_eq!((kind, p.len()), (b'D', 160));
            received.push((i, at));
            if conn.send_datagram(auth.seal(b'A', i, &[]).into()).is_err() {
                assert!(self.fault.closed(e) && elapsed(self.start) >= self.change.cut());
            }
            let mut inbox = self.inbox[here][dir].lock().unwrap();
            if let Some(old) = &inbox[g] {
                assert_eq!(old, p);
            } else {
                inbox[g] = Some(p.to_vec());
                drop(inbox);
                self.push(here, dir, g, p);
            }
        }
        json!({"received":received,"acks":acks})
    }
}

async fn trial(via: bool, fault: Fault, rates: [u64; 4], change: Change) {
    let [s, a, b, c] = rates;
    let kib = [a, b, c, 28, 28, 28, s, 28];
    let budgets = kib.map(|k| Arc::new(governor::RateLimiter::direct(quota(k * 1024))));
    let bytes = kib.map(|_| Arc::new(AtomicU64::new(0)));
    let mut taps = Vec::new();
    let mut links = Vec::new();
    for (e, ends) in ROUTES.into_iter().chain(FRIENDS).enumerate() {
        let audit = ends.map(|h| {
            let tap = Arc::new(Mutex::new(tunnel::Trace::default()));
            taps.push((h, tap.clone()));
            Some(tap)
        });
        links.push(
            tunnel::local_link(
                &credentials(e),
                ends.map(|h| &budgets[h]),
                ends.map(|h| &bytes[h]),
                audit,
            )
            .await
            .unwrap(),
        );
    }
    let friends = links.split_off(ROUTES.len());
    let poses = plan(true, Switch::Split)[0].clone();
    let mut events: Vec<_> = poses
        .iter()
        .enumerate()
        .map(|(i, j)| (j.at, false, i))
        .collect();
    events.extend((0..160).map(|g| (g as u64 * TICK, true, g)));
    events.sort_unstable();
    let base = Instant::now();
    let offset = 400 * MS;
    let start = base + Duration::from_nanos(offset);
    let stage = Arc::new(Stage {
        links,
        auth: std::array::from_fn(credentials),
        start,
        via,
        fault,
        change,
        standby: std::array::from_fn(|_| Mutex::new(Standby::default())),
        inbox: std::array::from_fn(|_| std::array::from_fn(|_| Mutex::new(vec![None; 160]))),
        attempts: Mutex::new(Vec::new()),
    });
    let mut readers = Vec::new();
    for e in 0..5 {
        for side in 0..2 {
            readers.push(tokio::spawn(stage.clone().read(e, side)));
        }
    }
    let peer_auth = [5, 6, 7, 8].map(credentials);
    for (k, link) in friends.iter().enumerate() {
        for (side, auth) in credentials(k + 5).into_iter().enumerate() {
            readers.push(tokio::spawn(receive(
                link[side].1.clone(),
                auth,
                poses.clone(),
                start,
            )));
        }
    }
    let rng = SystemRandom::new();
    let mut originals: Vec<[[u8; 160]; 2]> = Vec::new();
    let mut generated = Vec::new();
    wait_until(base, offset);
    let counters = || bytes.each_ref().map(|x| x.load(Ordering::Relaxed));
    let before = counters();
    for (at, is_stage, i) in events {
        wait_until(base, offset + at);
        if is_stage {
            if at == change.cut() {
                for (e, link) in stage.links.iter().enumerate() {
                    if fault.closed(e) {
                        for (side, (_, conn)) in link.iter().enumerate() {
                            if !change.remote() || ROUTES[e][side] == A {
                                conn.close(0u32.into(), b"withdraw");
                            }
                        }
                    }
                }
            }
            if change.notice() == Some(i) {
                let now = elapsed(start);
                for state in &stage.standby {
                    state.lock().unwrap().promote(now);
                }
                let g = i - 1;
                if change.replay(g, now) {
                    stage.retry(0, g, &originals[g][0]);
                    if let Some(p) = stage.inbox[B][1].lock().unwrap()[g].as_ref() {
                        stage.retry(1, g, p);
                    }
                }
            }
            let mut bodies = [[0u8; 160]; 2];
            let mut stamp = [0; 2];
            for (dir, origin) in [S, C].into_iter().enumerate() {
                rng.fill(&mut bodies[dir]).unwrap();
                stamp[dir] = elapsed(start);
                stage.push(origin, dir, i, &bodies[dir]);
            }
            generated.push(stamp);
            originals.push(bodies);
        } else {
            for (k, link) in friends.iter().enumerate() {
                for (side, (_, conn)) in link.iter().enumerate() {
                    let data = peer_auth[k][side].seal(b'D', i, &payload(&poses[i]));
                    conn.send_datagram(data.into()).unwrap();
                }
            }
        }
    }
    let mut ends = Vec::new();
    for reader in readers {
        ends.push(reader.await.unwrap());
    }
    for node in &stage.inbox {
        for (dir, inbox) in node.iter().enumerate() {
            for (g, p) in inbox.lock().unwrap().iter().enumerate() {
                if let Some(data) = p {
                    assert_eq!(data.as_slice(), originals[g][dir]);
                }
            }
        }
    }
    let after = counters();
    let mut costs = Vec::new();
    let mut totals = [0u64; 8];
    for (h, tap) in taps {
        for &(first, sent, n) in &tap.lock().unwrap().rows {
            if first >= start {
                costs.push((
                    h,
                    (first - start).as_nanos() as u64,
                    (sent - start).as_nanos() as u64,
                    n,
                ));
                totals[h] += u64::from(n);
            }
        }
    }
    for h in 0..8 {
        assert_eq!(totals[h], after[h] - before[h]);
    }
    println!(
        "source {}",
        json!({"via":via,"fault":format!("{fault:?}"),"kib":kib,
        "change":if matches!(change,Change::Rotate(..)){"Rotate".to_string()}else{format!("{change:?}")},
        "cut_ns":change.cut(),"observed":stage.standby.each_ref().map(|t|t.lock().unwrap().observed),
        "generated":generated,"attempts":*stage.attempts.lock().unwrap(),"ends":ends,"costs":costs})
    );
    for (ep, _) in stage.links.iter().chain(&friends).flatten() {
        ep.close(0u32.into(), b"done");
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
#[ignore = "eight loopback nodes, retain per-packet records locally"]
async fn source_loopback() {
    let mut cases = Vec::new();
    for via in [false, true] {
        for fault in [Fault::None, Fault::Edge, Fault::Revoke, Fault::Down] {
            cases.push((via, fault, [80; 4]));
        }
        for caps in [[56; 4], [40, 80, 80, 80], [80, 56, 80, 80]] {
            cases.push((via, Fault::None, caps));
        }
    }
    for &(via, fault, rates) in cases.iter().chain(cases.iter().rev()) {
        trial(via, fault, rates, Change::Fixed).await;
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
#[ignore = "standby S-B connection, replay at most the previous generation"]
async fn recovery_loopback() {
    use Change::*;
    let cases = [
        Exclusive,
        Notice(88, false),
        Notice(89, false),
        Notice(89, true),
        Notice(92, false),
        Notice(92, true),
        Peer,
    ];
    for &change in cases.iter().chain(cases.iter().rev()) {
        trial(true, Fault::Down, [40, 80, 80, 80], change).await;
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
#[ignore = "peer close with or without one authenticated frame retained locally"]
async fn repair_loopback() {
    use Change::*;
    for change in [Peer, Repair, Repair, Peer, Repair, Peer, Peer, Repair] {
        trial(true, Fault::Down, [40, 80, 80, 80], change).await;
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
#[ignore = "13 withdrawal times, S alternates between two pre-authorized proxies"]
async fn rotate_loopback() {
    for change in rotations() {
        trial(true, Fault::Down, [40, 80, 80, 80], change).await;
    }
}
