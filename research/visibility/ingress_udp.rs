//! Independently check the exported integer plan before either arm runs.
//! Ingress lane and nominal generation are independent of the exit lane.
use super::*;

const H: u64 = 17777;

#[derive(PartialEq)]
pub(super) struct Launches {
    pub(super) lanes: [Vec<(usize, usize, u64)>; 2],
    rank: Vec<usize>,
    pub(super) moved: usize,
}

impl Launches {
    fn empty(n: usize) -> Self {
        Self {
            lanes: [(); 2].map(|_| Vec::with_capacity(n / 2)),
            rank: vec![usize::MAX; n],
            moved: 0,
        }
    }

    fn push(&mut self, lane: usize, c: usize, g: usize, start: u64) {
        let rank = &mut self.rank[c * K + g];
        assert_eq!(*rank, usize::MAX, "duplicate launch");
        *rank = self.lanes[lane].len() * 2 + lane;
        self.lanes[lane].push((c, g, start));
        self.moved += usize::from(g % 2 != lane);
    }

    pub(super) fn position(&self, id: usize) -> usize {
        self.rank[id % CYCLES * K + id / CYCLES]
    }
}

fn valid(r: u64, start: u64, d: u64, previous: u64, q: u64) -> bool {
    start >= r.max(previous + H) && start <= d && d - start >= 2 * H + q
}

pub(super) fn load_pair(dir: &Path, prep: usize, m: &Model, required: &[Job]) -> [Launches; 2] {
    let mut old = Launches::empty(ALL);
    let mut new = Launches::empty(ALL);
    let mut due = vec![0; ALL];
    for job in required {
        due[compact(job.id)] = job.start / NS;
    }
    let sample = |c: usize, g: usize| c * 100 + usize::from(m.phase[g]);
    for c in 0..FRAMES {
        for g in 0..K {
            let n = sample(c, g);
            old.push(g % 2, c, g, (tick(n) - 9 * TICK).div_ceil(NS));
        }
    }
    let data = fs::read_to_string(dir.join(["original.csv", "early.csv"][prep])).unwrap();
    let mut lines = data.lines();
    assert_eq!(
        lines.next(),
        Some("lane,cycle,group,sample_ns,start_ns,target_ns")
    );
    let mut last = [0; 2];
    let q = [3172040, 3301187][prep];
    for line in lines {
        let mut parts = line.split(',');
        let [lane, cycle, group, r, start, d]: [u64; 6] =
            std::array::from_fn(|_| parts.next().unwrap().parse().unwrap());
        assert!(parts.next().is_none() && lane < 2 && cycle < FRAMES as u64 && group < K as u64);
        let (lane, c, g) = (lane as usize, cycle as usize, group as usize);
        let n = sample(c, g);
        let cut = due[g * FRAMES + c];
        assert_eq!(r, (tick(n) - 9 * TICK).div_ceil(NS));
        assert_eq!(d, if cut == 0 { tick(n + 54) / NS } else { cut });
        assert!(valid(r, start, d, last[lane], q));
        last[lane] = start;
        new.push(lane, c, g, start);
    }
    assert!(new.lanes.iter().all(|v| v.len() == ALL / 2));
    assert!(new.rank.iter().all(|&v| v < ALL));
    [old, new]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_cut_and_deadline_edges() {
        let (r, d, q) = (100000, 200000, 2000);
        let start = d - 2 * H - q;
        assert!(valid(r, start, d, 0, q));
        assert!(!valid(r, start + 1, d, 0, q));
        assert!(!valid(r, r - 1, d, 0, q));
        assert!(!valid(r, start, d, start - H + 1, q));
        assert!(valid(r, start, d, start - H, q));
    }

    #[test]
    fn lane_and_position_follow_actual_assignment() {
        let mut plan = Launches::empty(4);
        plan.push(1, 0, 0, 10);
        plan.push(0, 0, 1, 11);
        plan.push(0, 0, 3, 20);
        plan.push(1, 0, 2, 21);
        assert_eq!(plan.rank, [1, 0, 3, 2]);
        assert_eq!(plan.lanes[0], [(0, 1, 11), (0, 3, 20)]);
    }

    #[test]
    fn prune_follows_reassigned_predecessor_and_scheduled_wait() {
        let mut plan = Launches::empty(4);
        plan.push(1, 0, 2, 10);
        plan.push(1, 0, 0, 50);
        let job = Job {
            id: 0,
            gate: 0,
            ready: 0,
            start: 52 * NS,
            due: 72 * TICK,
        };
        let row = nested_udp::progress_udp::ingress(
            &[job],
            &[0],
            &[Fate::Absent],
            true,
            [
                (&[], &[]),
                (&[15 * NS, 0], &[(10 * NS, 20 * NS), (53 * NS, 0)]),
            ],
            Some(&plan),
        );
        assert_eq!(row, [1, 0, 1, 0, 0, 0, 3, 0, 0]);
    }

    #[test]
    #[should_panic]
    fn reject_duplicate_identity_even_if_rerouted() {
        let mut plan = Launches::empty(4);
        plan.push(1, 0, 0, 10);
        plan.push(0, 0, 0, 11);
    }
}
