//! Compile a dual timetable to runs of adjacent transmissions using the
//! bounded queue. Independently verify one circular period of the result.
//! Experiment only. All times relative to the nominal epoch PLUS J.
//! At R Mbit/s and 60 Hz one ns = 3*R ticks, one byte = 24000 ticks.
//! At 90 Hz both times are scaled by 3 so a ninth of one ms is integral.
#[path="egress_queue.rs"]
mod egress_queue;
use egress_queue::{Batch,Egress};

const BYTE: u64 = 24_000;

#[derive(Clone, Copy, Debug, Ord, PartialOrd, Eq, PartialEq)]
pub enum Kind {
    Feedback(u8),        // index 0..19, starting with up from depth 10
    Action(u32),         // first friend colour of this phase
    Reply(u8),           // epoch index 0..19
    Stage(u8),
}

#[derive(Clone, Copy, Debug, Ord, PartialOrd, Eq, PartialEq)]
struct Job {
    ready: u64,
    due: u64,
    bytes: u32,
    count: u32,
    kind: Kind,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Run {
    pub at: u64,
    pub job: usize,
    pub first: u32,
    pub count: u32,
}

#[derive(Debug)]
pub struct Plan {
    pub mbps: u32,
    pub allowance_ms: u32,
    pub reply_bytes: u32,
    pub action_bytes: u32,
    pub fold: bool,
    pub phases: Vec<u32>,
}

impl Plan {
    fn jobs(&self, fast: bool, spread: bool, later: u32) -> Result<(u64,Vec<Job>), &'static str> {
        if !(1..=1_000_000).contains(&self.mbps) || self.allowance_ms > 1
            || !matches!(self.reply_bytes,6|64) || (self.fold && self.reply_bytes != 64)
            || !matches!(self.phases.len(),50|100) || !(1..=1500).contains(&self.action_bytes)
            || !(1..=10000).contains(&self.phases.iter().map(|&x| x as u64).sum::<u64>())
        {
            return Err("invalid plan");
        }
        if fast && (self.phases.len() != 100 || self.fold) {return Err("90 Hz settings");}
        let ms = u64::from(self.mbps)*if fast {9_000_000} else {3_000_000};
        let j = u64::from(self.allowance_ms)*ms;
        let mut jobs = Vec::new();
        let mut add = |ready,deadline,bytes,count,kind| {
            if count != 0 {
                jobs.push(Job {ready, due: deadline-j, bytes, count, kind});
            }
        };
        for i in 0..20u8 {
            let t = u64::from(i)*25;
            let shared = self.fold && matches!(t,125|175|225);
            add(t*ms,(t+20)*ms,160,10010,Kind::Stage(i));
            add(t*ms,(t+20)*ms,self.reply_bytes,if shared {10000} else {10010},Kind::Reply(i));
            let depth = if i < 10 {10-i} else {i-9};
            let count = match depth {10=>5000, 9=>500, 8=>50, _=>10};
            let start = t+14;
            let (a,b) = if self.fold && (4..=9).contains(&i) {
                // Up from depths 6,4,2 with all other A head replies of this epoch.
                // Up from depths 5,3,1 with the remaining A head replies.
                if i%2 == 0 {(start+11,start+20)} else {(start,start+6)}
            } else {(start,start+20)};
            add(a*ms,b*ms,64,count,Kind::Feedback(i));
        }
        let samples = if fast {45} else {30};
        let bin = (500*ms/samples)/(self.phases.len() as u64);
        let mut first = 0;
        for (p,&count) in self.phases.iter().enumerate() {
            for k in 0..samples {
                let at = k*(500*ms/samples)+p as u64*bin;
                if spread {
                    let duration = u64::from(self.action_bytes)*3*BYTE;
                    if duration*u64::from(count) > bin {return Err("phase overflow");}
                    for i in 0..count {
                        let time = at+duration/2+duration*u64::from(i);
                        add(time,time+8*ms,self.action_bytes,1,Kind::Action(first+i));
                    }
                } else {
                    // Nominal epoch plus J. Additional staging time applies only
                    // to action readiness, never to the absolute deadline.
                    let late = u64::from(later)*ms/3;
                    let ready = (at+late)%(500*ms);
                    add(ready,ready+8*ms-late,self.action_bytes,count,Kind::Action(first));
                }
            }
            first += count;
        }
        jobs.sort_unstable();
        Ok((500*ms,jobs))
    }

    /// Build an offline calendar, rejecting overload, early starts, and any
    /// partial or non-cyclic schedule. No packet is admitted before readiness.
    pub fn compile(&self) -> Result<Calendar,&'static str> {
        self.build(false,false,0)
    }

    /// 45 samples in 500 ms. The optional stagger assigns each colour an
    /// individual recurring phase inside its nominal ninth-ms bin.
    pub fn compile90(&self, spread: bool) -> Result<Calendar,&'static str> {
        self.build(true,spread,0)
    }

    /// Delay friend admission by extra thirds of a millisecond beyond J.
    pub fn compile_staged(&self, later: u32) -> Result<Calendar,&'static str> {
        if later >= 24 || self.allowance_ms > 1 || later+3*self.allowance_ms >= 24 {
            return Err("no time for packet");
        }
        self.build(false,false,later)
    }

    fn build(&self, fast: bool, spread: bool, later: u32) -> Result<Calendar,&'static str> {
        let unit = if fast {3*BYTE} else {BYTE};
        let (period,jobs) = self.jobs(fast,spread,later)?;
        let mut q = Egress::new(jobs.len()*2,2_000_000,3_000_000_000);
        let mut now = 0;
        for lap in 0..4 {
            let epoch = lap*period;
            let mut runs: Vec<Run> = Vec::new();
            let mut i = 0;
            while now < epoch+period {
                if q.buffered().0 == 0 {
                    if i == jobs.len() {
                        now = epoch+period;
                        break;
                    }
                    now = now.max(epoch+jobs[i].ready);
                }
                while i < jobs.len() && epoch+jobs[i].ready <= now {
                    let j = jobs[i];
                    q.submit_ready(Batch {key: i,deadline: epoch+j.due,bytes:j.bytes,count:j.count})
                        .map_err(|_| "queue limit")?;
                    i += 1;
                }
                let pkt = q.try_dispatch(|p| {
                    let j = jobs[p.key];
                    if now < p.deadline-(j.due-j.ready) {return Err("early start");}
                    if now+u64::from(p.bytes)*unit > p.deadline {return Err("late finish");}
                    Ok(())
                })?.ok_or("empty dispatch")?;
                let at = now-epoch;
                let step = u64::from(pkt.bytes)*unit;
                now += step;
                if let Some(r) = runs.last_mut() {
                    if r.job == pkt.key && r.first+r.count == pkt.index
                        && r.at+u64::from(r.count)*step == at
                    {
                        r.count += 1;
                        continue;
                    }
                }
                runs.push(Run {at,job:pkt.key,first:pkt.index,count:1});
            }
            if i != jobs.len() {return Err("release past boundary");}
            if let Ok(slack) = audit(&jobs,period,&runs,unit) {
                return Ok(Calendar {period,jobs,runs,slack,unit});
            }
        }
        Err("no complete cyclic witness")
    }
}

/// Check the saved period without trusting the warm-up or the scheduler:
/// disjoint on the circle, every ordinal once, all jobs inside their windows.
fn audit(jobs: &[Job], period: u64, runs: &[Run], unit: u64) -> Result<[u64;4],&'static str> {
    let mut ordinals = vec![Vec::new();jobs.len()];
    let mut slack = [period;4];
    let mut end = 0;
    for r in runs {
        let job = jobs.get(r.job).ok_or("job")?;
        if r.at < end || r.at >= period || r.count == 0 {return Err("overlap");}
        let time = u64::from(job.bytes)*unit*u64::from(r.count);
        end = r.at+time;
        let start = if r.at < job.ready {r.at+period} else {r.at};
        if start+time > job.due {return Err("outside job window");}
        let group = match job.kind {
            Kind::Stage(_)=>0, Kind::Reply(_)=>1, Kind::Feedback(_)=>2, Kind::Action(_)=>3,
        };
        slack[group] = slack[group].min(job.due-start-time);
        ordinals[r.job].push((start,r.first,r.count));
    }
    if end > period+runs.first().ok_or("empty period")?.at {return Err("seam");}
    for (mut pieces,j) in ordinals.into_iter().zip(jobs) {
        pieces.sort_unstable();
        let mut done = 0;
        for (_,first,count) in pieces {
            if first != done || count > j.count-done {return Err("ordinal mismatch");}
            done += count;
        }
        if done != j.count {return Err("incomplete");}
    }
    Ok(slack)
}

pub struct Calendar {
    pub period: u64,
    pub unit: u64, // ticks per byte
    jobs: Vec<Job>,
    runs: Vec<Run>,
    pub slack: [u64;4],
}

impl Calendar {
    /// Chronological ranges. For Action(base), this run serves colours
    /// base+run.first through base+run.first+run.count-1 at bytes*unit intervals.
    pub fn iter(&self) -> impl Iterator<Item=(Run,Kind,u32)> + '_ {
        self.runs.iter().map(|&r| (r,self.jobs[r.job].kind,self.jobs[r.job].bytes))
    }
}

// The fixture contains only local generated integers, no external parser.
fn examples() -> impl Iterator<Item=Plan> {
    include_str!("dual-inputs.csv").lines().map(|line| {
        let a: Vec<u32> = line.split(',').map(|v|v.parse().unwrap()).collect();
        Plan {reply_bytes:a[0], allowance_ms:a[1], mbps:a[2], action_bytes:a[3],
              fold:a[4] == 1, phases:a[5..].to_vec()}
    })
}

fn fast_examples() -> impl Iterator<Item=(Plan,bool)> {
    include_str!("ninety-inputs.csv").lines().map(|line| {
        let a: Vec<u32> = line.split(',').map(|v|v.parse().unwrap()).collect();
        (Plan {reply_bytes:a[0], allowance_ms:a[1], mbps:a[2], action_bytes:a[3],
               fold:false, phases:a[5..].to_vec()}, a[4]==1)
    })
}

fn main() {

    let fast = std::env::args().nth(1).as_deref()==Some("--90");
    let feature = if fast {"spread"} else {"fold"};
    println!("reply,J,mbps,action_bytes,{feature},colours,runs,opportunities,stage_ticks,reply_ticks,feedback_ticks,friend_ticks");
    let settings: Vec<_> = if fast {fast_examples().collect()} else {examples().map(|p|(p,false)).collect()};
    for (plan,spread) in settings {
        let cal = if fast {plan.compile90(spread)} else {plan.compile()}.expect("calendar");
        let packets: u32 = cal.iter().map(|(r,_,_)|r.count).sum();
        let [a,b,c,d] = cal.slack;
        println!("{},{},{},{},{},{},{},{},{a},{b},{c},{d}",plan.reply_bytes,plan.allowance_ms,
                 plan.mbps,plan.action_bytes,(plan.fold || spread) as u8,plan.phases.iter().sum::<u32>(),
                 cal.runs.len(),packets);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn repeat_on_the_circle_and_check_original_four() {
        let reference = [
            [0,38438400,24474240,320],
            [640,38439040,27953920,0],
            [2080,39447040,16267360,0],
            [320,46626080,15067520,0],
        ];
        assert_eq!(examples().count(),12);
        for (i,p) in examples().enumerate() {
            let c = p.compile().unwrap();
            let mut charges = [0;4];
            for (r,kind,_) in c.iter() {
                let k = match kind {
                    Kind::Stage(_)=>0, Kind::Reply(_)=>1,
                    Kind::Feedback(_)=>2, Kind::Action(_)=>3,
                };
                charges[k] += r.count;
            }
            let n: u32 = p.phases.iter().sum();
            assert_eq!(charges,[200200,200200-30*u32::from(p.fold),11240,30*n]);
            if i < 4 {
                assert_eq!(c.slack,reference[i].map(|v| v*1000u64));
            } else {
                assert_eq!(n,10000);
            }
        }
    }

    #[test]
    fn smaller_rate_or_larger_actions_fail() {
        for mut plan in examples().skip(4) {
            if plan.action_bytes == 160 {plan.mbps -= 1;} else {plan.action_bytes += 1;}
            assert!(plan.compile().is_err());
        }
    }

    #[test]
    fn full_population_at_ninety_hz() {
        assert_eq!(fast_examples().count(),8);
        for (mut plan,spread) in fast_examples() {
            let cal = plan.compile90(spread).unwrap();
            assert_eq!(cal.unit,72000);
            let mut samples = [0u8;10000];
            for (run,kind,_) in cal.iter() {
                if let Kind::Action(base) = kind {
                    for i in 0..run.count {
                        samples[(base+run.first+i) as usize] += 1;
                    }
                }
            }
            assert!(samples.iter().all(|&n|n == 45));
            if plan.action_bytes == 48 {plan.mbps -= 1;} else {plan.action_bytes += 1;}
            assert!(plan.compile90(spread).is_err());
        }
    }

    #[test]
    fn reject_false_certificate() {
        let p = examples().nth(3).unwrap();
        let mut c = p.compile().unwrap();
        c.runs.pop();
        assert!(audit(&c.jobs,c.period,&c.runs,BYTE).is_err());
        // Ready at t=90. Appearing at t=2 must mean t=102 on the circle,
        // which is past the deadline. A legitimate tail at t=100 is allowed.
        let job = Job { ready:90*BYTE,due:101*BYTE,bytes:1,count:1,kind:Kind::Reply(0) };
        let r = Run { at:2*BYTE,job:0,first:0,count:1 };
        assert!(audit(&[job],100*BYTE,&[r],BYTE).is_err());
        assert!(audit(&[job],100*BYTE,&[Run {at:0,..r}],BYTE).is_ok());
    }
}
