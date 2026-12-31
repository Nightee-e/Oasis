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
struct Stage {
    links: Vec<Link>,
    auth: [[Auth; 2]; 5],
    start: Instant,
    via: bool,
    fault: Fault,
    inbox: [[Mutex<Vec<Option<Vec<u8>>>>; 2]; 8],
    attempts: Mutex<Vec<(usize, usize, usize, u64, &'static str)>>,
}

impl Stage {
    fn push(&self, node: usize, dir: usize, g: usize, body: &[u8]) {
        for (e, mask) in lanes(self.via, g).into_iter().enumerate() {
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
                } else if self.fault.closed(e) && at >= CUT {
                    "closed"
                } else {
                    match self.links[e][dir].1.send_datagram(data.into()) {
                        Ok(()) => "queued",
                        Err(_) if self.fault.closed(e) && elapsed(self.start) >= CUT => "closed",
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
                assert!(self.fault.closed(e) && elapsed(self.start) >= CUT);
                break;
            };
            let (kind, i, p) = auth.read(&msg).unwrap();
            let g = i / 2;
            assert!(g < 160 && lanes(self.via, g)[e] & (1 << (i % 2)) != 0);
            let at = elapsed(self.start);
            if kind == b'A' && p.is_empty() {
                acks.push((i, at));
                continue;
            }
            assert_eq!((kind, p.len()), (b'D', 160));
            received.push((i, at));
            if conn.send_datagram(auth.seal(b'A', i, &[]).into()).is_err() {
                assert!(self.fault.closed(e) && elapsed(self.start) >= CUT);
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

async fn trial(via: bool, fault: Fault, rates: [u64; 4]) {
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
    let mut originals = Vec::new();
    let mut generated = Vec::new();
    wait_until(base, offset);
    let counters = || bytes.each_ref().map(|x| x.load(Ordering::Relaxed));
    let before = counters();
    for (at, is_stage, i) in events {
        wait_until(base, offset + at);
        if is_stage {
            if at == CUT {
                for (e, link) in stage.links.iter().enumerate() {
                    if fault.closed(e) {
                        for (_, conn) in link {
                            conn.close(0u32.into(), b"withdraw");
                        }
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
        trial(via, fault, rates).await;
    }
}
