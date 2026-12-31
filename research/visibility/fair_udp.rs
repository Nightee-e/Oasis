//! The grant and mandatory reservations are identical. Measure both grant policies
//! with exact spacing protection on two assignments of the optional positions.
use super::*;

const EXTRA: &str = concat!(
    ",usable,possible,input_cover,released_cover,s0,s1,s2,s3,covered,steady,alternate,alt_steady,",
    "over192,over1us,over10us,max_wait_ns,",
    "w_group,w_first,w_unselected,w_absent,w_late_input,w_gate,w_skipped,w_failed,",
    "w_late_call,w_lost,w_late_decode,w_timely"
);
const ACCESS: &str = ",only,only_usable,only_ok,common_ok,common_coverage,common_steady";
const CHANGE: &str = ",gain_cover,drop_cover,gain_slot,drop_slot";

fn at_slot(jobs: &[Job], start: u64) -> Option<usize> {
    jobs.binary_search_by_key(&start, |j| j.start)
        .ok()
        .map(|i| jobs[i].id)
}

fn stage(paid: u64, limit: u64, x: Fate) -> u8 {
    if paid.div_ceil(NS) * NS > limit {
        assert!(matches!(x, Fate::Absent | Fate::LateInput | Fate::Gate));
        return 0;
    }
    match x {
        Fate::Absent | Fate::LateInput => 1,
        Fate::Gate => 2,
        Fate::Timely => 4,
        Fate::Unselected | Fate::LateCall => unreachable!(),
        _ => 3,
    }
}

fn record(stages: &mut [u8], i: usize, status: u8) {
    let v = &mut stages[i / HZ];
    *v = (*v).max(status);
}

fn hits(stages: &[u8]) -> Vec<bool> {
    stages.iter().map(|&v| v == 4).collect()
}

fn coverage(stages: &[u8]) -> [usize; 6] {
    let mut row = [0; 6];
    for group in stages.chunks_exact(SECONDS) {
        for (sec, &v) in group.iter().enumerate() {
            if v == 4 {
                row[sec] += 1;
                row[4] += 1;
            }
        }
        if group.iter().all(|&v| v == 4) {
            row[5] += 1;
        }
    }
    row
}

fn detail(
    c: &mut Capture,
    jobs: &[Job],
    other: &[Job],
    bounds: &[u64],
    mixed: bool,
) -> (Vec<bool>, Vec<bool>) {
    let mut stages = vec![0; K * SECONDS];
    let mut alternate = vec![0; K * SECONDS];
    let mut common = vec![0; K * SECONDS];
    let mut only = [0usize; 3];
    let mut slots = Vec::new();
    let mut mandatory = c.fate.clone();
    let (mut usable, mut previous) = (0, 0);
    let mut waits = [0usize; 4];
    for (i, j) in jobs.iter().enumerate() {
        let stamp = c.stamps[i];
        let k = compact(j.id);
        if bounds[i] != 0 {
            let status = stage(j.start + WIDTH, bounds[i], c.fate[k]);
            usable += usize::from(status > 0);
            mandatory[k] = Fate::Unselected;
            record(&mut stages, k, status);
            // Relabel only positions active under both layouts. Suppressed
            // positions do not have an observed outcome in this arm.
            if let Some(id) = at_slot(other, j.start) {
                record(&mut alternate, compact(id), status);
                record(&mut common, k, status);
                slots.push(status == 4);
            } else {
                assert!(mixed);
                only[0] += 1;
                only[1] += usize::from(status > 0);
                only[2] += usize::from(status == 4);
            }
        } else if stamp != DROP {
            let delay = (stamp / NS - attempt(j, previous).div_ceil(NS)) as usize;
            for (n, t) in waits.iter_mut().zip([192, 1000, 10000]) {
                *n += usize::from(delay > t);
            }
            waits[3] = waits[3].max(delay);
        }
        if stamp != DROP {
            previous = stamp;
        }
    }
    let row = &mut c.impact;
    row.push(usable);
    for s in 1..=3 {
        row.push(stages.iter().filter(|&&v| v >= s).count());
    }
    row.extend(coverage(&stages));
    row.extend(&coverage(&alternate)[4..]);
    let worst = diagnose(&mandatory);
    row.extend(waits);
    row.extend([worst.group, worst.first]);
    row.extend(worst.bins);
    if mixed {
        row.extend(only);
        row.push(slots.iter().filter(|&&v| v).count());
        row.extend(&coverage(&common)[4..]);
    }
    (hits(&stages), slots)
}

fn paired(
    prior: &Path,
    roots: [&Path; 2],
    model: &Model,
    prep: usize,
    mixed: bool,
) -> ([Vec<Job>; 2], Vec<bool>, [Vec<u64>; 2]) {
    let [[required, left, all_left], [again, right, all_right]] =
        roots.map(|root| plans(prior, root, model, prep));
    let jobs = if mixed {
        [left, right]
    } else {
        [all_left, all_right]
    };
    assert!(required
        .iter()
        .map(|j| (j.id, j.start))
        .eq(again.iter().map(|j| (j.id, j.start))));
    let mut keep = vec![false; ALL];
    for j in required {
        keep[compact(j.id)] = true;
    }
    let bounds = jobs
        .each_ref()
        .map(|plan| limits(plan, |j| keep[compact(j.id)]));
    let mut ids = vec![None; ALL];
    for j in &jobs[0] {
        ids[compact(j.id)] = Some((j.gate, j.start));
    }
    for j in &jobs[1] {
        let index = compact(j.id);
        let (gate, start) = ids[index].take().expect("grant differs");
        assert_eq!(gate, j.gate);
        if keep[index] {
            assert_eq!(start, j.start);
        }
    }
    assert!(ids.iter().all(Option::is_none));
    (jobs, keep, bounds)
}

pub(crate) fn run(input: &Path, prior: &Path, roots: [&Path; 2], mixed: bool) {
    let (m, _) = load(input);
    let cases = [0, 1].map(|p| paired(prior, roots, &m, p, mixed));
    let packets = udp::packets();
    let frames = frames();
    let columns = format!("{GUARD}{EXTRA}{}{CHANGE}", if mixed { ACCESS } else { "" });
    println!("{HEADER}{columns}");
    for trial in 0..6 {
        for prep in [trial % 2, 1 - trial % 2] {
            let (plans, keep, bounds) = &cases[prep];
            let first = (trial + prep) % 2;
            let pair = [first, 1 - first];
            let mut captures = pair.map(|v| {
                measure(
                    &m,
                    &plans[v],
                    &frames,
                    &packets,
                    2,
                    Policy::Skip,
                    Mode::Guard(&bounds[v], true),
                )
            });
            let stats = [0, 1].map(|i| {
                let v = pair[i];
                detail(
                    &mut captures[i],
                    &plans[v],
                    &plans[1 - v],
                    &bounds[v],
                    mixed,
                )
            });
            let (a, x) = &stats[first];
            for (c, (b, y)) in captures.iter_mut().zip(&stats) {
                c.impact.extend(changes(a, b));
                c.impact.extend(changes(x, y));
                assert_eq!(c.impact.len(), columns.matches(',').count());
            }
            report(trial, prep, pair, captures, keep);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn match_absolute_slots_not_index_after_masking() {
        let other = [(10, 3), (30, 2), (40, 1)].map(|(start, id)| Job {
            id,
            start,
            gate: 0,
            ready: 0,
            due: 0,
        });
        assert_eq!(at_slot(&other, 20), None);
        assert_eq!(at_slot(&other, 30), Some(2));
        assert_eq!(at_slot(&other, 41), None);
    }

    #[test]
    fn count_distinct_groups_per_nominal_second() {
        let mut stages = vec![0; 2 * SECONDS];
        for i in [0, 1, HZ - 1, HZ, 2 * HZ, 3 * HZ, FRAMES + HZ] {
            record(&mut stages, i, 4);
        }
        record(&mut stages, HZ - 1, 2);
        record(&mut stages, FRAMES + 2 * HZ, 3);
        assert_eq!(coverage(&stages), [1, 2, 1, 1, 5, 1]);
    }

    #[test]
    fn matched_positions_can_reach_different_groups() {
        let mut a = [0; 8];
        let mut b = [0; 8];
        for i in [0, 1] {
            record(&mut a, i, 4);
        }
        for i in [0, FRAMES] {
            record(&mut b, i, 4);
        }
        assert_eq!(coverage(&a)[4], 1);
        assert_eq!(coverage(&b)[4], 2);
        assert_eq!(changes(&hits(&a), &hits(&b)), [1, 0]);
    }

    #[test]
    fn rounding_and_eligibility_are_not_release() {
        let p = 100 * NS;
        assert_eq!(stage(p, p, Fate::Timely), 4);
        assert_eq!(stage(p + 1, p + NS - 1, Fate::Gate), 0);
        assert_eq!(stage(p, p, Fate::LateInput), 1);
        assert_eq!(stage(p, p, Fate::Gate), 2);
        assert_eq!(stage(p, p, Fate::Skipped), 3);
        assert_eq!(stage(p, p, Fate::LateDecode), 3);
    }
}
