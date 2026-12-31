//! Fixed assignments. Compare the extra pack timestamp against the existing
//! clocks. Read and aggregate all worker buffers only after both hops finish.
use super::*;

pub(in super::super) const EXTRA: &str = concat!(
    ",source_failed,source_missing,w_group,w_first,w_unselected,w_absent,w_late_input,",
    "w_gate,w_skipped,w_failed,w_late_call,w_lost,w_late_decode,w_timely,",
    "packed_late,after_pack,w_packed_late,w_after_pack,",
    "pack_gap_ns,ready_gap_ns,release_gap_ns,call_gap_ns,decode_gap_ns,",
    "miss_group,miss_first,miss_len,miss_span_ns,gap_group,gap_before,gap_after,gap_ns,",
    "miss_unselected,miss_absent,miss_late_input,miss_gate,miss_skipped,miss_failed,",
    "miss_late_call,miss_lost,miss_late_decode,miss_timely,miss_packed_late,miss_after_pack"
);

fn pack_index(id: usize) -> usize {
    (id % CYCLES) * (K / 2) + (id / CYCLES) / 2
}

// Each slice is one worker. No inferred stall before the first or after the
// last observation. A gap alone cannot distinguish idleness from descheduling.
fn gap(stamps: &[u64]) -> usize {
    let mut times: Vec<_> = stamps.iter().copied().filter(|&t| t > DROP).collect();
    times.sort_unstable();
    (times.windows(2).map(|p| p[1] - p[0]).max().unwrap_or(0) / NS) as usize
}

// Group-major decode stamps, zero for every missed deadline. Longest streak
// includes censored edges. Longest elapsed interval needs both endpoints.
fn interruptions(marks: &[u64], width: usize) -> [usize; 8] {
    assert_eq!(marks.len() % width, 0);
    let mut best = [0; 8];
    for (g, row) in marks.chunks_exact(width).enumerate() {
        let mut start = 0;
        for end in 0..=width {
            if end < width && row[end] == 0 {
                continue;
            }
            let ns = if start > 0 && end < width {
                assert!(row[end] > row[start - 1]);
                ((row[end] - row[start - 1]) / NS) as usize
            } else {
                0
            };
            if end - start > best[2] {
                best[..4].copy_from_slice(&[g, start, end - start, ns]);
            }
            if ns > best[7] {
                best[4..].copy_from_slice(&[g, start - 1, end, ns]);
            }
            start = end + 1;
        }
    }
    best
}

pub(in super::super) fn detail(
    jobs: &[Job],
    limits: &[u64],
    fate: &[Fate],
    ready: &[AtomicU64],
    stamps: &[u64],
    packed: [&[u64]; 2],
    sinks: &[(Vec<u64>, Vec<u64>, usize)],
    order: Option<&ingress_udp::Launches>,
) -> Vec<usize> {
    let on = !packed[0].is_empty();
    assert_eq!(sinks.len(), 2);
    let mut mandatory = fate.to_vec();
    let mut marks = vec![0; ALL];
    let mut pack_late = vec![false; ALL];
    let mut counts = [0; 2];
    for (job, &limit) in jobs.iter().zip(limits) {
        let i = compact(job.id);
        let lane = udp::lane(job.id, 2);
        if fate[i] == Fate::Timely {
            marks[i] = sinks[lane].1[job.id];
        }
        if limit != 0 {
            mandatory[i] = Fate::Unselected;
        }
        if on {
            let at = if let Some(plan) = order {
                let rank = plan.position(job.id);
                packed[rank % 2][rank / 2]
            } else {
                packed[lane][pack_index(job.id)]
            };
            let arrival = ready[i].load(Ordering::Relaxed);
            assert!(arrival == 0 || at <= arrival);
            if fate[i] == Fate::LateInput {
                pack_late[i] = at > job.start;
                if limit == 0 {
                    counts[usize::from(!pack_late[i])] += 1;
                }
            }
        }
    }
    let worst = diagnose(&mandatory);
    let split = |rows: &[Fate], first: usize, n: usize| {
        let mut out = [0; 2];
        if on {
            for i in first..first + n {
                if rows[i] == Fate::LateInput {
                    out[usize::from(!pack_late[i])] += 1;
                }
            }
        }
        out
    };
    let mut out = vec![worst.group, worst.first];
    out.extend(worst.bins);
    out.extend(counts);
    out.extend(split(&mandatory, worst.group * FRAMES + worst.first, HZ));
    let mut gaps = [0; 5];
    gaps[2] = gap(stamps);
    for lane in 0..2 {
        let arrivals: Vec<_> = if let Some(plan) = order {
            plan.lanes[lane]
                .iter()
                .map(|&(c, g, _)| ready[g * FRAMES + c].load(Ordering::Relaxed))
                .collect()
        } else {
            ready
                .chunks_exact(FRAMES)
                .skip(lane)
                .step_by(2)
                .flatten()
                .map(|v| v.load(Ordering::Relaxed))
                .collect()
        };
        gaps[0] = gaps[0].max(gap(packed[lane]));
        gaps[1] = gaps[1].max(gap(&arrivals));
        gaps[3] = gaps[3].max(gap(&sinks[lane].0));
        gaps[4] = gaps[4].max(gap(&sinks[lane].1));
    }
    out.extend(gaps);
    let seq = interruptions(&marks, FRAMES);
    out.extend(seq);
    let start = seq[0] * FRAMES + seq[1];
    let mut bins = [0; 10];
    for &x in &fate[start..start + seq[2]] {
        bins[x as usize] += 1;
    }
    out.extend(bins);
    out.extend(split(fate, start, seq[2]));
    out
}

const PRUNE: &str = concat!(
    ",cut_required,cut_optional,before_late,queued_late,in_pack_late,after_pack_loss,",
    "resume_gap_ns,pack_max_ns,send_max_ns"
);

pub(in super::super) fn expired(enter: u64, start: u64) -> bool {
    enter > start
}

fn resume_delay(previous: u64, nominal: u64, enter: u64) -> u64 {
    enter - previous.max(nominal)
}

type Work<'a> = (&'a [u64], &'a [(u64, u64)]);

pub(in super::super) fn ingress(
    jobs: &[Job],
    limits: &[u64],
    fate: &[Fate],
    enabled: bool,
    lanes: [Work<'_>; 2],
    order: Option<&ingress_udp::Launches>,
) -> [usize; 9] {
    let mut row = [0; 9];
    for (job, &limit) in jobs.iter().zip(limits) {
        let (lane, k, nominal) = if let Some(plan) = order {
            let rank = plan.position(job.id);
            (rank % 2, rank / 2, plan.lanes[rank % 2][rank / 2].2 * NS)
        } else {
            (
                udp::lane(job.id, 2),
                pack_index(job.id),
                job.due - 72 * TICK,
            )
        };
        let (packed, work) = lanes[lane];
        let (enter, ret) = work[k];
        let at = packed[k];
        let previous = if k == 0 {
            0
        } else {
            work[k - 1].0.max(work[k - 1].1)
        };
        assert!(enter >= nominal.max(previous));
        let delay = resume_delay(previous, nominal, enter);
        row[6] = row[6].max((delay / NS) as usize);
        let state = fate[compact(job.id)];
        let late = expired(enter, job.start);
        assert_eq!(ret == 0, enabled && late);
        if ret == 0 {
            assert!(at == 0 && state == Fate::Absent);
            row[usize::from(limit != 0)] += 1;
        } else {
            assert!(enter <= at && at <= ret);
            row[7] = row[7].max(((at - enter) / NS) as usize);
            row[8] = row[8].max(((ret - at) / NS) as usize);
        }
        if limit == 0 {
            if late {
                assert!(matches!(state, Fate::Absent | Fate::LateInput));
                row[2] += 1;
                row[3] += usize::from(previous > job.start);
            } else if at > job.start {
                assert!(matches!(state, Fate::Absent | Fate::LateInput));
                row[4] += 1;
            } else if matches!(state, Fate::Absent | Fate::LateInput) {
                row[5] += 1;
            }
        }
    }
    row
}

// Same order as the eight mandatory counts in HEADER. Rows refer to
// the original order even in trials that measure the new order first.
fn transitions(base: &[Fate], current: &[Fate], keep: &[bool]) -> [usize; 64] {
    let stage = |f| match f {
        Fate::Absent => 0,
        Fate::LateInput => 1,
        Fate::Gate => 2,
        Fate::Skipped => 3,
        Fate::Failed => 4,
        Fate::Lost => 5,
        Fate::LateDecode => 6,
        Fate::Timely => 7,
        _ => unreachable!(),
    };
    let mut counts = [0; 64];
    for (i, &required) in keep.iter().enumerate() {
        if required {
            counts[8 * stage(base[i]) + stage(current[i])] += 1;
        }
    }
    counts
}

pub(crate) fn run(
    input: &Path,
    prior: &Path,
    root: &Path,
    partial: bool,
    prune: bool,
    launches: Option<&Path>,
) {
    let (m, _) = load(input);
    let cases = [0, 1].map(|p| {
        let [required, mixed, full] = plans(prior, root, &m, p);
        let orders = launches.map(|dir| ingress_udp::load_pair(dir, p, &m, &required));
        let jobs = if partial { mixed } else { full };
        let mut keep = vec![false; ALL];
        for j in required {
            keep[compact(j.id)] = true;
        }
        let bounds = limits(&jobs, |j| keep[compact(j.id)]);
        (jobs, keep, bounds, orders)
    });
    let packets = udp::packets();
    let frames = frames();
    let more = if prune { PRUNE } else { "" };
    let moved = if launches.is_some() { ",rerouted" } else { "" };
    let columns = format!("{GUARD}{EXTRA}{more}{moved},partial");
    let combined = prune && launches.is_some();
    let mut header = format!("{HEADER}{columns}");
    if combined {
        for k in 0..64 {
            header.push_str(&format!(",x_{}_{}", k / 8, k % 8));
        }
    }
    println!("{header}");
    for trial in 0..6 {
        for prep in [trial % 2, 1 - trial % 2] {
            let (jobs, keep, bounds, orders) = &cases[prep];
            let first = (trial + prep) % 2;
            let pair = [first, 1 - first];
            let mut captures = pair.map(|v| {
                let mut c = measure(
                    &m,
                    jobs,
                    &frames,
                    &packets,
                    2,
                    Policy::Skip,
                    if let Some(plans) = orders {
                        Mode::Ordered(bounds, &plans[v], prune)
                    } else if prune {
                        Mode::Prune(bounds, v == 1)
                    } else {
                        Mode::Progress(bounds, v == 1)
                    },
                );
                if let Some(plans) = orders {
                    c.impact.push(plans[v].moved);
                }
                c.impact.push(usize::from(partial));
                assert_eq!(c.impact.len(), columns.matches(',').count());
                c
            });
            if combined {
                for i in 0..2 {
                    let counts = transitions(&captures[first].fate, &captures[i].fate, keep);
                    captures[i].impact.extend(counts);
                }
            }
            report(trial, prep, pair, captures, keep);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn transition_matrix_uses_mandatory_ids_in_baseline_order() {
        use Fate::*;
        let old = [Timely, LateDecode, Absent, Gate, Timely];
        let new = [Skipped, Timely, Lost, Timely, Timely];
        let row = transitions(&old, &new, &[true, true, true, false, true]);
        assert_eq!(row.iter().sum::<usize>(), 4);
        for (i, j) in [(7, 3), (6, 7), (0, 5), (7, 7)] {
            assert_eq!(row[8 * i + j], 1);
        }
    }

    #[test]
    fn prune_only_after_an_assigned_start() {
        assert!(!expired(99, 100));
        assert!(!expired(100, 100));
        assert!(expired(101, 100));
        assert!(!expired(101, u64::MAX));
    }

    #[test]
    fn deduct_idle_time_and_previous_work_only_once() {
        assert_eq!(resume_delay(50, 100, 103), 3);
        assert_eq!(resume_delay(110, 100, 113), 3);
        assert_eq!(resume_delay(100, 100, 100), 0);
    }

    #[test]
    fn no_gap_between_lanes_or_across_group_edges() {
        let mut stamps = [15 * NS, 0, 9 * NS, DROP, 10 * NS];
        assert_eq!(gap(&mut stamps), 5);
        assert_eq!(gap(&mut [0, DROP, 2 * NS]), 0);
        let marks = [3, 0, 0, 11, 12, 0, 0, 0].map(|x| x * NS);
        assert_eq!(interruptions(&marks, 4), [1, 1, 3, 0, 0, 0, 3, 8]);
    }

    #[test]
    fn right_censor_and_longest_elapsed_gap_are_distinct() {
        let marks = [0, 0, 0, 5, 6, 2, 0, 0, 18, 19].map(|x| x * NS);
        assert_eq!(interruptions(&marks, 5), [0, 0, 3, 0, 1, 0, 3, 16]);
        let interior = [1, 0, 0, 14, 40].map(|x| x * NS);
        assert_eq!(interruptions(&interior, 5), [0, 1, 2, 13, 0, 3, 4, 26]);
        assert_eq!(interruptions(&[0; 5], 5), [0, 0, 5, 0, 0, 0, 0, 0]);
    }

    #[test]
    fn nominal_clock_is_shared_across_cycles_and_lanes() {
        for i in [0, 1, 88, 89, 90, FRAMES - 1] {
            for g in 0..K {
                let slot = pack_index(g * CYCLES + i);
                assert_eq!(slot, i * (K / 2) + g / 2);
            }
        }
    }
}
