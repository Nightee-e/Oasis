//! Compile against the small lookup module, then visit every emitted appointment.
mod shared_calendar;
use shared_calendar::{Calendar,TICKS,GROUPS,JOBS};
use std::{env,fs,path::Path};

fn main() {
    let input=env::args_os().nth(1).expect("shared_scan DIRECTORY");
    let root=Path::new(&input);
    let slots=fs::read(root.join("slots.bin")).unwrap();
    let phases=fs::read(root.join("phases.bin")).unwrap();
    assert_eq!(slots.len(),TICKS);
    assert_eq!(phases.len(),GROUPS);
    let report=fs::read_to_string(root.join("shared-schedule.csv")).unwrap();
    let mut checked=0;
    for name in ["original","early"] {
        for policy in ["aligned","rotated","uniform"] {
            let prefix=format!("{name}-{policy}");
            let data=fs::read(root.join(format!("{prefix}.bin"))).unwrap();
            let limits=fs::read(root.join(format!("{prefix}-bounds.bin"))).unwrap();
            let calendar=Calendar::new(&data,&phases,&slots,&limits).unwrap();
            let mut seen=vec![false;JOBS];
            for (t,&n) in slots.iter().enumerate() {
                let tick=(t+TICKS) as u64;
                for k in 0..n {
                    if let Some(x)=calendar.get(tick,k) {
                        let g=usize::from(x.group);
                        let index=x.nominal as usize/100%90*GROUPS+g;
                        assert_eq!(x.nominal%100,u64::from(phases[g]));
                        assert!(!seen[index]);
                        assert!((u64::from(limits[index])..=62).contains(&(tick-x.nominal)));
                        seen[index]=true;
                    }
                }
                assert_eq!(calendar.get(tick,n),None);
            }
            let completed=seen.iter().filter(|&&x|x).count();
            let key=format!("{name},{policy},");
            let row=report.lines().find(|row|row.starts_with(&key)).unwrap();
            assert_eq!(completed,row.split(',').nth(4).unwrap().parse::<usize>().unwrap());
            println!("{prefix},{completed}");
            checked+=1;
        }
    }
    assert_eq!(checked,6);
}
