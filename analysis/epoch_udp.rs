//! Two group senders, one local receiver. Synthetic poses and fault injection only.

#[allow(dead_code)]
#[path = "../research/visibility/frame_udp.rs"]
mod frame_udp;
use std::net::UdpSocket;
use std::time::{Duration, Instant};
use std::{fs, thread};

const A: usize = 0;
const F: usize = 1;
const NS: u64 = 1_000_000_000;
const GROUP: [usize; 2] = [8, 12]; // dual_exchange: slots 0 and 312 into right region 500008

// One pre-installed table pair. The connected socket selects the peer.
fn grant(epoch: u8, mode: usize) -> [u8; 4] {
    [b'O', 1, epoch, mode as u8]
}

fn allowed(epoch: u8, local: usize, notice: &[u8]) -> bool {
    notice == grant(epoch, local)
}

#[derive(Clone, Copy, Debug, PartialEq)]
struct Job {
    at: u64,
    sample9: u64,
    cycle: usize,
    lane: usize,
    base: bool,
}

fn conflicts(jobs: &[Job]) -> usize {
    jobs.windows(2)
        .filter(|pair| pair[0].at + 596 * 8 > pair[1].at)
        .count()
}

fn read(path: &str) -> Vec<Job> {
    let raw = fs::read_to_string(path).unwrap();
    let mut lines = raw.lines();
    let header: Vec<_> = lines.next().unwrap().split(',').collect();
    let shift = header.iter().position(|k| *k == "shift_ns");
    let layer = header.iter().position(|k| *k == "layer");
    let mut jobs = Vec::new();
    for line in lines {
        let row: Vec<_> = line.split(',').collect();
        if row[1] != "pose" {
            continue;
        }
        let lane = match row[2] {
            "0" => 0,
            "312" => 1,
            _ => continue,
        };
        let cycle: usize = row[4].parse().unwrap();
        let at: u64 = row[5].parse().unwrap();
        let u = shift.map_or(0, |k| row[k].parse::<u64>().unwrap());
        let sample9 = (100 * cycle as u64 + 16) * 1_000_000 + 9 * u;
        assert!(
            cycle < 90 && 9 * at >= sample9 + 9_000_000 && 9 * (at + 4768) <= sample9 + 72_000_000
        );
        jobs.push(Job {
            at,
            sample9,
            cycle,
            lane,
            base: layer.is_some_and(|k| row[k] == "base"),
        });
    }
    assert_eq!(conflicts(&jobs), 0);
    jobs
}

fn tables(left: &str, right: &str) -> [Vec<Job>; 2] {
    let mut a = read(left);
    let f = read(right);
    for job in &mut a {
        job.base = f.contains(&Job { base: true, ..*job });
    }
    let common = f.iter().filter(|j| j.lane == 0 && j.base).count();
    assert!(matches!(common, 34 | 35));
    for lane in 0..2 {
        let count = |v: &[Job]| v.iter().filter(|j| j.lane == lane).count();
        assert_eq!((count(&a), count(&f)), ([common + 45, common][lane], 45));
        for row in [&a, &f] {
            assert_eq!(
                row.iter().filter(|j| j.lane == lane && j.base).count(),
                common
            );
        }
    }
    [a, f]
}

// Authorize a nominal second in advance. Losing the notice removes only the bonus.
fn select(tables: &[Vec<Job>; 2], local: [usize; 2], enabled: [bool; 2]) -> Vec<Job> {
    let mut jobs = Vec::new();
    for lane in 0..2 {
        jobs.extend(
            tables[local[lane]]
                .iter()
                .copied()
                .filter(|j| j.lane == lane && (j.base || enabled[lane])),
        );
    }
    jobs.sort_by_key(|j| j.at);
    jobs
}

fn plan(tables: &[Vec<Job>; 2], rx: &UdpSocket, tx: &[UdpSocket; 2]) -> Vec<Job> {
    let common = tables[F].iter().filter(|j| j.base).count();
    let mut output = Vec::new();
    let mut stale = 0;
    // Receiver choice, sender choices, and which epoch of notice reaches each sender.
    let cases = [
        (A, [A, A], [Some(0), Some(0)]),
        (F, [A, F], [Some(0), Some(1)]),
        (A, [A, F], [Some(2), Some(1)]),
        (F, [F, F], [None, None]),
        (F, [F, F], [Some(4), Some(4)]),
        (A, [F, A], [Some(5), Some(5)]),
    ];
    for (sec, &(mode, local, delivered)) in cases.iter().enumerate() {
        let mut enabled = [false; 2];
        for lane in 0..2 {
            let mut buf = [0; 16];
            if let Some(prev) = delivered[lane] {
                rx.send_to(
                    &grant(prev as u8, cases[prev].0),
                    tx[lane].local_addr().unwrap(),
                )
                .unwrap();
            }
            let size = match tx[lane].recv(&mut buf) {
                Ok(n) => n,
                Err(e)
                    if matches!(
                        e.kind(),
                        std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut
                    ) =>
                {
                    0
                }
                Err(e) => panic!("{e}"),
            };
            enabled[lane] = allowed(sec as u8, local[lane], &buf[..size]);
            assert_eq!(
                enabled[lane],
                delivered[lane] == Some(sec) && mode == local[lane]
            );
        }
        let jobs = select(tables, local, enabled);
        assert_eq!(conflicts(&jobs), 0);
        assert!(jobs.iter().all(|j| tables[mode].contains(j)));
        assert_eq!(jobs.iter().filter(|j| j.base).count(), common);
        let bad = conflicts(&select(tables, local, [true, true]));
        if sec == 1 || sec == 2 {
            stale += bad;
        }
        eprintln!(
            "epoch {sec} grants {enabled:?} scheduled {} unsafe_conflicts {bad}",
            jobs.len()
        );
        for mut job in jobs {
            job.at += sec as u64 * NS;
            job.sample9 += sec as u64 * 9 * NS;
            job.cycle += sec * 90;
            output.push(job);
        }
    }
    assert!(stale > 0);
    assert_eq!(conflicts(&output), 0);
    assert_eq!(output.len(), if common == 68 { 531 } else { 540 });
    output
}

fn datagram(job: Job) -> [u8; 416] {
    let g = GROUP[job.lane];
    let tick = job.cycle % 90;
    let mut frames = [frame_udp::sample(0, 90); 104];
    for i in g * 8..g * 8 + 8 {
        frames[i] = frame_udp::sample(tick * 10000 + i, 90);
    }
    let mut b = [0; 416];
    b[..4].copy_from_slice(&[b'P', 1, (job.cycle / 90) as u8, job.lane as u8]);
    frame_udp::write(&mut b[4..], g, 50, &frames, true);
    b[12..16].copy_from_slice(&(tick as u32).to_le_bytes());
    b
}

fn send(
    jobs: &[(Job, [u8; 416])],
    lane: usize,
    sock: &UdpSocket,
    origin: Instant,
) -> Vec<(usize, u64)> {
    let mut calls = Vec::new();
    for (i, (job, b)) in jobs.iter().enumerate().filter(|(_, p)| p.0.lane == lane) {
        let target = origin + Duration::from_nanos(job.at);
        let ahead = target.saturating_duration_since(Instant::now());
        thread::sleep(ahead.saturating_sub(Duration::from_micros(250)));
        while Instant::now() < target {
            std::hint::spin_loop();
        }
        calls.push((i, origin.elapsed().as_nanos() as u64));
        assert_eq!(sock.send(b).unwrap(), 416);
    }
    calls
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    assert!(
        args.len() == 3 || (args.len() == 4 && args[3] == "--long-read"),
        "epoch_udp aligned.csv fair.csv [--long-read]"
    );
    let tables = tables(&args[1], &args[2]);
    let socket = || {
        let s = UdpSocket::bind("127.0.0.1:0").unwrap();
        s.set_read_timeout(Some(Duration::from_millis(20))).unwrap();
        s
    };
    let rx = socket();
    if args.len() == 4 {
        rx.set_read_timeout(Some(Duration::from_millis(250)))
            .unwrap();
    }
    let tx = [socket(), socket()];
    for s in &tx {
        s.connect(rx.local_addr().unwrap()).unwrap();
    }
    let jobs: Vec<_> = plan(&tables, &rx, &tx)
        .into_iter()
        .map(|j| (j, datagram(j)))
        .collect();
    let mut index = [[None; 540]; 2];
    for (i, (j, _)) in jobs.iter().enumerate() {
        assert!(index[j.lane][j.cycle].replace(i).is_none());
    }
    let mut arrived = vec![0; jobs.len()];
    let mut called = vec![0; jobs.len()];
    let (mut raw, mut idle) = (0, 0);
    let origin = Instant::now() + Duration::from_millis(80);
    thread::scope(|scope| {
        let workers = [0, 1].map(|lane| {
            let s = &tx[lane];
            let data = &jobs;
            scope.spawn(move || send(data, lane, s, origin))
        });
        let mut b = [0u8; 417];
        while origin.elapsed() < Duration::from_millis(6150) && raw < jobs.len() {
            let (n, src) = match rx.recv_from(&mut b) {
                Ok(pair) => pair,
                Err(e)
                    if matches!(
                        e.kind(),
                        std::io::ErrorKind::WouldBlock | std::io::ErrorKind::TimedOut
                    ) =>
                {
                    idle += 1;
                    continue;
                }
                Err(e) => panic!("{e}"),
            };
            raw += 1;
            let Some(lane) = tx.iter().position(|s| s.local_addr().unwrap() == src) else {
                continue;
            };
            if n != 416 || b[..2] != [b'P', 1] || b[2] >= 6 || b[3] as usize != lane {
                continue;
            }
            let Some((key, frames)) = frame_udp::read(&b[4..n], 90, 50, true) else {
                continue;
            };
            let end = origin.elapsed().as_nanos() as u64;
            if key % 1250 != GROUP[lane] {
                continue;
            }
            let cycle = b[2] as usize * 90 + key / 1250;
            let i = index[lane][cycle].expect("not scheduled");
            assert_eq!(b[..n], jobs[i].1);
            assert_eq!(
                frames[0].seq,
                ((GROUP[lane] * 8) as u64) << 32 | (cycle % 90) as u64
            );
            assert_eq!(arrived[i], 0);
            arrived[i] = end;
        }
        for w in workers {
            for (i, t) in w.join().unwrap() {
                called[i] = t;
            }
        }
    });
    eprintln!(
        "raw {raw} timeouts {idle} decoded {}",
        arrived.iter().filter(|&&t| t != 0).count()
    );
    println!("lane,cycle,base,sample_ninth_ns,slot_ns,call_ns,decode_ns");
    for (i, (j, _)) in jobs.iter().enumerate() {
        assert!(called[i] >= j.at);
        println!(
            "{},{},{},{},{},{},{}",
            j.lane,
            j.cycle,
            u8::from(j.base),
            j.sample9,
            j.at,
            called[i],
            arrived[i]
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn grant_is_bound_to_version_mode_and_sample_second() {
        let a = grant(1, A);
        assert!(allowed(1, A, &a));
        assert!(!allowed(2, A, &a));
        assert!(!allowed(0, A, &a));
        assert!(!allowed(1, F, &a));
        assert!(!allowed(1, A, &[]));
        assert!(!allowed(1, A, &a[..3]));
        let mut other = a;
        other[0] ^= 1;
        assert!(!allowed(1, A, &other));
    }

    #[test]
    fn stale_and_current_can_book_the_same_receiver() {
        let old = Job {
            at: 7_400_000,
            sample9: 16_000_000,
            cycle: 0,
            lane: 0,
            base: false,
        };
        let new = Job { lane: 1, ..old };
        assert_eq!(conflicts(&[old, new]), 1);
        assert_eq!(
            conflicts(&[
                old,
                Job {
                    at: old.at + 4767,
                    ..new
                }
            ]),
            1
        );
        assert_eq!(
            conflicts(&[
                old,
                Job {
                    at: old.at + 4768,
                    ..new
                }
            ]),
            0
        );
        assert_eq!(conflicts(&[new]), 0);
    }

    #[test]
    fn two_eligible_edges_never_share_a_receiver() {
        for mode in [A, F] {
            for sent_a in [false, true] {
                for sent_f in [false, true] {
                    let notice = grant(1, mode);
                    let x = sent_a && allowed(1, A, &notice);
                    let y = sent_f && allowed(1, F, &notice);
                    assert!(!(x && y));
                }
            }
        }
    }
}
