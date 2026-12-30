//! Check an activation certificate using the production-format calendar reader.
//! Ticks are already aligned. Only the choice of version can vary by endpoint.
#[path = "../research/visibility/shared_calendar.rs"]
mod shared_calendar;
use shared_calendar::{Calendar,GROUPS,TICKS};
use std::{env,fs,path::Path};

fn verify(a:&Calendar,b:&Calendar,slots:&[u8],gate:usize,radius:usize)->[u64;3] {
    assert!(gate<TICKS && radius<TICKS);
    let pivot = (2*TICKS+gate) as u64;
    let h = radius as u64;
    let mut last = [None;GROUPS];
    let mut first = [None;GROUPS];
    let mut changed_at_edge = false;
    for tick in pivot-TICKS as u64..pivot+TICKS as u64+63 {
        for sub in 0..slots[tick as usize%TICKS] {
            let old = a.get(tick,sub);
            let new = b.get(tick,sub);
            if (pivot-h..pivot+h).contains(&tick) {
                assert_eq!(old,new,"activation skew changes a selection");
            }
            if tick+1==pivot-h || tick==pivot+h {
                changed_at_edge |= old!=new;
            }
            let chosen = if tick<pivot {old} else {new};
            assert_eq!(chosen.filter(|x|x.nominal<pivot),old.filter(|x|x.nominal<pivot));
            assert_eq!(chosen.filter(|x|x.nominal>=pivot),new.filter(|x|x.nominal>=pivot));
            if let Some(item) = chosen {
                let i = item.group as usize;
                if item.nominal<pivot {
                    last[i]=Some((item.nominal,tick));
                } else if first[i].is_none() {
                    first[i]=Some((item.nominal,tick));
                }
            }
        }
    }
    assert!(changed_at_edge,"radius not tight at this gate");
    let (mut peak,mut gap,mut run)=(0,0,0);
    for g in 0..GROUPS {
        let (p,x)=last[g].unwrap();
        let (q,y)=first[g].unwrap();
        assert!(x<y && (q-p)%100==0);
        peak=peak.max(y+10-p);
        gap=gap.max(y-x);
        run=run.max((q-p)/100-1);
    }
    [peak,gap,run]
}

fn main() {
    let args:Vec<_>=env::args_os().collect();
    assert_eq!(args.len(),4,"switch_scan OLD NEW REPORT_CSV");
    let old=Path::new(&args[1]);
    let new=Path::new(&args[2]);
    let report=fs::read_to_string(&args[3]).unwrap();
    assert_eq!(report.lines().count(),3);
    for (row,name) in report.lines().skip(1).zip(["original-rotated","early-rotated"]) {
        let mut fields=row.split(',');
        assert_eq!(fields.next(),Some(name));
        let nums:Vec<_>=fields.map(|x|x.parse::<u64>().unwrap()).collect();
        assert_eq!(nums.len(),17);
        let read=|path:&Path|fs::read(path.join(format!("{name}.bin"))).unwrap();
        let shared=|file:&str|{
            let data=fs::read(old.join(file)).unwrap();
            assert_eq!(data,fs::read(new.join(file)).unwrap());
            data
        };
        let phase=shared("phases.bin");
        let slots=shared("slots.bin");
        let lag=shared(&format!("{name}-bounds.bin"));
        let (a,b)=(read(old),read(new));
        let x=Calendar::new(&a,&phase,&slots,&lag).unwrap();
        let y=Calendar::new(&b,&phase,&slots,&lag).unwrap();
        let (gate,h)=(nums[9] as usize,nums[10] as usize);
        assert_eq!(verify(&x,&y,&slots,gate,h),nums[11..14]);
        assert_eq!(verify(&y,&x,&slots,gate,h),nums[14..17]);
        println!("{name},{gate},{h}");
    }
}
