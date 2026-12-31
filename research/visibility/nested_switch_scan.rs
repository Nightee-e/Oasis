//! Replay both local activation extremes and the common nominal owner. No network.
#[allow(dead_code)]
mod nested_switch;
use nested_switch::{calendar::{Class,Grant,HALF},Switch,Tables,Window};
use std::{env,fs,path::Path};

const T:usize=9000;
const K:usize=1250;
const GENERATIONS:usize=270;
const SEAM:u64=9000+2293;
const SAFE:Window=Window{first:SEAM-996,owner:SEAM,last:SEAM+996};

fn quality(bits:&[bool])->(usize,usize) {
    let mut floor=90;
    let mut longest=0;
    for group in bits.chunks_exact(GENERATIONS) {
        let mut n=group[..90].iter().filter(|&&v|v).count();
        floor=floor.min(n);
        for j in 90..GENERATIONS {
            n=n+usize::from(group[j])-usize::from(group[j-90]);
            floor=floor.min(n);
        }
        longest=longest.max(group.split(|&v|v).map(|x|x.len()).max().unwrap());
    }
    (floor,longest)
}

fn replay(t:&Tables,gate:&str,reverse:bool) {
    let hand=Switch::prepare(t,[21,22],reverse,SAFE).unwrap();
    let early=hand.activate(SAFE.first).unwrap();
    let late=hand.activate(SAFE.last).unwrap();
    let center=hand.activate(SEAM).unwrap();
    assert!(hand.activate(SAFE.first-1).is_err() && hand.activate(SAFE.last+1).is_err());
    let mut required=vec![false;K*GENERATIONS];
    let mut partial=required.clone();
    let mut all=required.clone();
    let mut expected=required.clone();
    let (mut ambiguous,mut extra,mut accepted)=(0,0,0);
    // Generate the expected selected IDs directly by nominal ownership.
    for tick in 0..(3*T+62) as u64 {
        for k in 0..t.slots[(tick%T as u64) as usize] {
            for after in [false,true] {
                if let Some(r)=hand.layout(after).request(0,tick,k) {
                    if (r.nominal>=SEAM)!=after || r.nominal>=3*T as u64 {continue}
                    let id=r.pair.group as usize*GENERATIONS+r.nominal as usize/100;
                    assert!(!expected[id]);
                    expected[id]=true;
                }
            }
            let a=early.request(0,tick,k);
            let b=late.request(0,tick,k);
            assert_eq!(a,b);
            assert_eq!(a,center.request(0,tick,k));
            let Some(r)=a else {continue};
            if r.nominal>=3*T as u64 {continue}
            let after=r.nominal>=SEAM;
            assert_eq!(r,hand.layout(after).request(0,tick,k).unwrap());
            assert_eq!(r.version,if after {22} else {21});
            let receiver=late.request(r.pair.right,tick,k).unwrap();
            assert_eq!(receiver.pair,r.pair);
            assert_eq!(receiver.version,r.version);
            assert_eq!(receiver.nominal,r.nominal);
            let id=r.pair.group as usize*GENERATIONS+r.nominal as usize/100;
            assert!(!all[id]);
            all[id]=true;
            let mut grant=Grant{request:r,send_mask:255,receive_mask:255,
                                sender_half:true,receiver_half:true};
            assert!(r.permitted(&grant,r.nominal));
            if (SAFE.first..SAFE.last).contains(&tick) {
                // Counting a counterfactual. Local layout tags would disagree.
                let x=hand.layout(true).request(0,tick,k).unwrap();
                let y=hand.layout(false).request(0,tick,k).unwrap();
                assert_ne!(x.version,y.version);
                grant.request=if after {y} else {x};
                assert!(!r.permitted(&grant,r.nominal));
                grant.request=r;
                ambiguous+=1;
            }
            grant.sender_half=false;
            required[id]=r.permitted(&grant,r.nominal);
            assert_eq!(required[id],r.class==Class::Required);
            grant.sender_half=(r.nominal/100+u64::from(r.pair.group))%2==0;
            grant.receiver_half=(r.pair.right-HALF)%3!=0;
            partial[id]=r.permitted(&grant,r.nominal);
            if !required[id] {
                assert_ne!(after,reverse);
                extra+=1;
                accepted+=usize::from(partial[id]);
            }
        }
    }
    assert_eq!(expected,all);
    let floor=if gate=="early" {79} else {80};
    for mask in [&required,&partial,&all] {assert_eq!(quality(mask),(floor,2))}
    let count=required.iter().filter(|&&x|x).count();
    assert_eq!(count,3*if gate=="early" {106932} else {107430});
    assert!(ambiguous>0 && accepted>0 && accepted<extra);
    println!("{gate},{},{count},{extra},{accepted},{ambiguous},{floor},2",usize::from(reverse));
}

fn check_inputs(root:&Path,old:&Path,gate:&str) {
    let read=|p:&Path,name:&str| fs::read(p.join(name)).unwrap();
    let shared=|name:&str| {
        let x=read(root,name);
        assert_eq!(x,read(old,name));
        x
    };
    let carry=String::from_utf8(shared("carry.txt")).unwrap().split_whitespace()
        .map(|v|v.parse().unwrap()).collect::<Vec<u16>>();
    let file=format!("{gate}-rotated.bin");
    let t=Tables{old:&read(old,&file),nested:&read(root,&file),phase:&shared("phases.bin"),
                 slots:&shared("slots.bin"),carry:&carry,lag:&shared(&format!("{gate}-rotated-bounds.bin"))};
    for reverse in [false,true] {
        let bad=Window{first:9553,owner:9553,last:9553};
        assert!(matches!(Switch::prepare(&t,[2,3],reverse,bad),Err("straddling appointment")));
        if gate=="early" {
            let too_wide=Window{first:SAFE.first-1,owner:SEAM,last:SAFE.last+1};
            assert!(matches!(Switch::prepare(&t,[2,3],reverse,too_wide),Err("activation changes routing")));
        }
        replay(&t,gate,reverse);
    }
}

fn main() {
    let args:Vec<_>=env::args().collect();
    assert_eq!(args.len(),3,"nested_switch_scan SPREAD_1000 NESTED");
    println!("gate,reverse,required,optional,enabled,local_tag_disagreements,floor,longest");
    for gate in ["early","original"] {
        check_inputs(Path::new(&args[2]),Path::new(&args[1]),gate);
    }
}
