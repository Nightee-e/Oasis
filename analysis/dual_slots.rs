//! Compile one second of simultaneous full-duplex port matchings, D64, J = 1 ms.

const HIGH: usize = 306;
const FRAME_NS: usize = 596 * 8;

fn calendar(
    split: bool,
    aligned: bool,
    mut emit: impl FnMut(usize, &'static str, usize, usize, usize, usize),
) {
    let low: [Vec<_>; 4] = std::array::from_fn(|p| (HIGH..1250).filter(|g| g % 4 == p).collect());
    let mut cursor = [0; 4];
    for j in 0..40 {
        let origin = j * 25_000_000;
        let edge = (j % 20).min(19 - j % 20);
        let feedback = [5000, 500, 50, 10][edge.min(3)];
        let mut busy = [vec![], vec![]];
        let mut free: [Vec<_>; 5] = std::array::from_fn(|_| vec![]);
        let phase = |g: usize| (g % 4 + 4 - j % 4) % 4;
        let through = |k| k * HIGH * 29 / 40;
        for i in through(j)..through(j + 1) {
            let g = i % HIGH;
            busy[phase(g) / 2].push(g);
        }
        for g in 0..HIGH {
            free[phase(g)].push(g);
            if phase(g) == 0 {
                free[4].push(g);
            }
        }
        for p in 0..4 {
            let r = phase(p);
            let count = match (edge, r) {
                (0, 0) => 0,
                (0, _) if aligned => [100, 112, 112, 100][p],
                (0, _) => [100, 110, 110, 100][p],
                (1, 0) => 112,
                (_, 0) if aligned => 152,
                (_, 0) => [152, 153, 153, 152][p],
                _ => low[p].len(),
            };
            for i in 0..count {
                let bucket = if r == 0 && i >= count / 2 { 4 } else { r };
                free[bucket].push(low[p][cursor[p]]);
                cursor[p] = (cursor[p] + 1) % low[p].len();
            }
        }

        let mut at = origin + 1_000_000;
        for (i, (first, n)) in [(0, 5000), (5000, 4000), (9000, 1010)]
            .into_iter()
            .enumerate()
        {
            emit(j, "stage", first, n, 0, at);
            at += 160 * 8 * n;
            if i < 2 {
                for &g in &busy[i] {
                    let tick = 225 * j + 16 + 25 * phase(g);
                    emit(j, "pose", g, 1, tick / 100, at);
                    at += FRAME_NS;
                }
            }
        }
        emit(j, "reply", 0, 10010, 0, at);
        assert!(at + 10010 * 64 * 8 <= origin + 20_000_000);
        at = origin + 20_000_000;
        let first = if split && j % 20 == 19 { 3500 } else { 0 };
        for (r, ids) in free.iter().enumerate() {
            if r == 2 && first != 0 {
                emit(j, "feedback", 0, first, 0, at);
                at += first * 64 * 8;
            }
            if r == 3 {
                emit(j, "feedback", first, feedback - first, 0, at);
                at += (feedback - first) * 64 * 8;
                let late = origin + 26_000_000 - (ids.len() + free[4].len()) * FRAME_NS;
                assert!(at <= late);
                at = late;
            }
            let cycle = (225 * j + 116 + 25 * r) / 100;
            for &g in ids {
                emit(j, "pose", g, 1, cycle, at);
                at += FRAME_NS;
            }
        }
    }
}

fn main() {
    use std::io::{self, Write};
    let args: Vec<_> = std::env::args().skip(1).collect();
    assert!(
        args.is_empty() || args == ["--split-feedback"] || args == ["--fixed-base"],
        "usage: slots [--split-feedback | --fixed-base]"
    );
    let mut out = io::BufWriter::new(io::stdout().lock());
    writeln!(out, "period,kind,id,count,cycle,start_ns").unwrap();
    calendar(
        !args.is_empty(),
        args == ["--fixed-base"],
        |j, kind, g, n, c, at| writeln!(out, "{j},{kind},{g},{n},{c},{at}").unwrap(),
    );
    out.flush().unwrap();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn complete_second_and_phase() {
        let mut seen = vec![[false; 90]; 1250];
        let mut end = 1_000_000;
        let mut public = [[0; 3]; 40];
        calendar(false, false, |j, kind, id, n, cycle, start| {
            assert!(start >= end);
            let width = match kind {
                "pose" => {
                    assert_eq!(n, 1);
                    assert!(!seen[id][cycle]);
                    seen[id][cycle] = true;
                    let sample = (100 * cycle + 16 + 25 * (id % 4)) * 1_000_000;
                    assert!(9 * start >= sample + 9_000_000);
                    assert!(9 * (start + 596 * 8) <= sample + 72_000_000);
                    596
                }
                _ => {
                    let k = ["stage", "reply", "feedback"]
                        .iter()
                        .position(|&v| v == kind)
                        .unwrap();
                    assert_eq!(id, public[j][k]);
                    public[j][k] += n;
                    [160, 64, 64][k]
                }
            };
            end = start + width * n * 8;
        });
        assert!(end <= 1_001_000_000);
        for (g, row) in seen.iter().enumerate() {
            assert_eq!(
                row.iter().filter(|&&v| v).count(),
                if g < 306 { 79 } else { 34 }
            );
        }
        for (j, totals) in public.iter().enumerate() {
            let distance = (j % 20).min(19 - j % 20);
            assert_eq!(
                *totals,
                [10010, 10010, [5000, 500, 50, 10][distance.min(3)]]
            );
        }
    }
}
