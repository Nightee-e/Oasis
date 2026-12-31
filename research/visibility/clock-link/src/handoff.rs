//! Six loopback nodes. A and B take turns serving the public edge to C.
use super::*;

#[derive(Clone, Copy, Debug)]
enum Switch {
    Stable,
    Cut,
    Overlap,
    Gap,
}

fn plan(dual: bool, switch: Switch) -> [Vec<Job>; 5] {
    let mut jobs = std::array::from_fn(|_| Vec::new());
    for mut j in schedule(9).into_iter().filter(|j| j.k == usize::from(dual)) {
        j.at -= j.k as u64 * STRIDE;
        if j.pose.is_some() {
            for group in &mut jobs[..3] {
                group.push(j);
            }
        } else {
            let (end, begin) = match switch {
                Switch::Stable => (160, 160),
                Switch::Cut => (80, 80),
                Switch::Overlap => (96, 80),
                Switch::Gap => (80, 96),
            };
            if j.g < end {
                jobs[3].push(j);
            }
            if j.g >= begin {
                jobs[4].push(j);
            }
        }
    }
    jobs
}

#[test]
fn ownership_by_generation() {
    for dual in [false, true] {
        let n = if dual { 320 } else { 200 };
        for (switch, old, new, total, distinct) in [
            (Switch::Stable, n, 0, n, 160),
            (Switch::Cut, n / 2, n / 2, n, 160),
            (Switch::Overlap, n * 6 / 10, n / 2, n * 11 / 10, 160),
            (Switch::Gap, n / 2, n * 4 / 10, n * 9 / 10, 144),
        ] {
            let jobs = plan(dual, switch);
            for stream in &jobs[..3] {
                assert_eq!(stream.len(), 140);
                assert!(stream.iter().all(|j| j.pose.is_some()));
            }
            let (a, b) = (&jobs[3], &jobs[4]);
            assert_eq!((a.len(), b.len(), a.len() + b.len()), (old, new, total));
            let mut seen = [false; 160];
            for j in a.iter().chain(b) {
                seen[j.g] = true;
            }
            assert_eq!(seen.iter().filter(|x| **x).count(), distinct);
            if matches!(switch, Switch::Cut) {
                assert!(a.iter().all(|j| j.g < 80) && b.iter().all(|j| j.g >= 80));
            }
        }
    }
}

// Edges 0..2 always carry the original friend traffic. C is common to 3 and 4.
const EDGES: [[usize; 2]; 5] = [[0, 3], [1, 4], [2, 5], [0, 2], [1, 2]];
fn credentials(edge: usize) -> [Auth; 2] {
    std::array::from_fn(|who| Auth {
        key: hmac::Key::new(hmac::HMAC_SHA256, &[19 + edge as u8; 32]),
        mode: b'L',
        run: 9,
        who: who as u8,
    })
}

async fn receive(conn: quinn::Connection, auth: Auth, jobs: Vec<Job>, start: Instant) -> Value {
    let deadline = (start + Duration::from_millis(6500)).into();
    let mut seen = vec![None; jobs.len()];
    let mut ack = seen.clone();
    while let Ok(msg) = tokio::time::timeout_at(deadline, conn.read_datagram()).await {
        let msg = msg.unwrap();
        let (kind, i, p) = auth.read(&msg).unwrap();
        let j = &jobs[i];
        let delay = || (elapsed(start) - j.at).div_ceil(1000);
        match kind {
            b'D' if seen[i].is_none() && valid(j, p) => {
                seen[i] = Some(delay());
                conn.send_datagram(auth.seal(b'A', i, &[]).into()).unwrap();
            }
            b'A' if p.is_empty() && ack[i].is_none() => ack[i] = Some(delay()),
            _ => panic!("unexpected datagram"),
        }
    }
    json!({"received_us":seen,"ack_us":ack})
}

async fn measure(dual: bool, switch: Switch, b: u64, c: u64) {
    use std::sync::Arc;
    let kib = [56, b, c, 28, 28, 28];
    let budgets = kib.map(|v| Arc::new(governor::RateLimiter::direct(quota(v * 1024))));
    let wire = kib.map(|_| Arc::new(AtomicU64::new(0)));
    let mut links = Vec::new();
    let jobs = plan(dual, switch);
    let mut events = Vec::new();
    let auth = [0, 1, 2, 3, 4].map(credentials);
    for (e, ends) in EDGES.iter().enumerate() {
        links.push(
            tunnel::local_link(&auth[e], ends.map(|h| &budgets[h]), ends.map(|h| &wire[h]))
                .await
                .unwrap(),
        );
        events.extend(jobs[e].iter().enumerate().map(|(i, j)| (j.at, e + 1, i)));
    }
    // Sample counters before dispatching any job on the boundary.
    events.extend([0, 2000, 2400, 4001].map(|t| (t * MS, 0, 0)));
    events.sort_unstable();
    let base = Instant::now();
    let offset = 400 * MS;
    let start = base + Duration::from_nanos(offset);
    let mut readers = Vec::new();
    for (e, link) in links.iter().enumerate() {
        for (who, a) in credentials(e).into_iter().enumerate() {
            readers.push(tokio::spawn(receive(
                link[who].1.clone(),
                a,
                jobs[e].clone(),
                start,
            )));
        }
    }
    let sample = || {
        let from = elapsed(start);
        let bytes = wire.each_ref().map(|x| x.load(Ordering::Relaxed));
        (from, bytes, elapsed(start))
    };
    let mut samples = Vec::new();
    for (at, tag, i) in events {
        wait_until(base, offset + at);
        if tag == 0 {
            samples.push(sample());
            continue;
        }
        let e = tag - 1;
        for (who, (_, conn)) in links[e].iter().enumerate() {
            let msg = auth[e][who].seal(b'D', i, &payload(&jobs[e][i]));
            conn.send_datagram(msg.into()).unwrap();
        }
    }
    let mut ends = Vec::new();
    for reader in readers {
        ends.push(reader.await.unwrap());
    }
    samples.push(sample());
    println!(
        "{}",
        json!({"mode":if dual {"D"} else {"T"}, "switch":format!("{switch:?}"),
        "kib":kib, "samples":samples, "ends":ends})
    );
    for (ep, _) in links.into_iter().flatten() {
        ep.close(0u32.into(), b"done");
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
#[ignore = "five local QUIC links per case, two orders, about three minutes"]
async fn handoff_loopback() {
    let mut cases = Vec::new();
    for dual in [false, true] {
        for s in [Switch::Stable, Switch::Cut, Switch::Overlap, Switch::Gap] {
            cases.push((dual, s, 56, 56));
        }
        cases.push((dual, Switch::Overlap, 56, if dual { 76 } else { 66 }));
        cases.push((dual, Switch::Cut, if dual { 50 } else { 45 }, 56));
        cases.push((dual, Switch::Cut, 28, 56));
    }
    for &(dual, s, b, c) in cases.iter().chain(cases.iter().rev()) {
        measure(dual, s, b, c).await;
    }
}
