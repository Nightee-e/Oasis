//! rustc --edition=2021 -O frame_sweep.rs; ./frame_sweep [--vectors]
mod frame_codec;
use frame_codec::*;
use std::f64::consts::FRAC_1_SQRT_2 as R;

struct Generator(u64);

impl Generator {
    fn number(&mut self) -> f64 {
        self.0 = self.0.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        (self.0>>32) as f64/2147483648. - 1.
    }
    // Uniform S^3 by normalising samples in a 4-ball.
    fn rotation(&mut self) -> [f32;4] {
        loop {
            let q: [f64;4] = std::array::from_fn(|_| self.number());
            let n: f64 = q.iter().map(|x| x*x).sum();
            if n>0. && n<=1. {return q.map(|x| (x/n.sqrt()) as f32)}
        }
    }
    fn sample(&mut self, i: u64, remote: bool) -> (Frame,Anchor) {
        let d = if remote {[8192,16384,32768,65536,131072,999950][i as usize%6]} else {0};
        let a = Anchor {slot:(i%10000) as u16,epoch:1+(i/10000) as u32,metres:[d,-d,d]};
        let mut f = Frame {seq:(1<<62)+i,micros:u64::MAX-4_000_000_000+i*16667,parts:[[0.;7];3]};
        for k in 0..3 {
            f.parts[0][k]=(f64::from(a.metres[k])+self.number()*31.9) as f32;
            for j in 1..3 {
                f.parts[j][k]=(f64::from(f.parts[0][k])+self.number()*1.9) as f32;
            }
        }
        for v in &mut f.parts {v[3..].copy_from_slice(&self.rotation())}
        (f,a)
    }
}

fn error(v: &[f32;7], w: &[f32;7]) -> (f64,f64) {
    let square = |x: f64| x*x;
    let pos = (0..3).map(|i|square(f64::from(v[i])-f64::from(w[i]))).sum::<f64>().sqrt();
    let dot = |a: &[f32;7],b: &[f32;7]| {
        (3..7).map(|i|f64::from(a[i])*f64::from(b[i])).sum::<f64>()
    };
    let cosine = dot(v,w).abs()/(dot(v,v)*dot(w,w)).sqrt();
    (pos*1000.,2.*cosine.min(1.).acos().to_degrees())
}

fn angle_bound(t: Tier) -> f64 {
    let h = R/((1<<t.bits())-1) as f64;
    let drift = 3.*h+3.*h*h;
    let d = drift/(0.5+(0.25-drift).sqrt());
    let chord = (3.*h*h+d*d).sqrt() + 2e-7;
    4.*(chord/2.).asin().to_degrees()
}

fn hex(v: &[u8]) -> String {
    v.iter().map(|x|format!("{x:02x}")).collect()
}

fn vectors() {
    let mut g = Generator(0x5eed);
    println!("case,tier,anchor,receipt,raw,packed,decoded");
    for i in 0..5 {
        let (mut f,a)=g.sample(i*10001,i>2);
        if i==0 {
            f.parts = [
                [-32.,0.,31.9999, 0.,0.,0.,-1.],
                [-34.,2.,31.9999, 0.5,-0.5,0.5,0.5],
                [-30.,-2.,31.9999, -0.5,0.5,-0.5,-0.5],
            ];
        }
        if i==2 {
            f.parts[0][..3].fill(0.);
            for v in &mut f.parts[1..] {v[..3].fill(2.)}
        }
        if i==1 {
            for (j,q) in f.parts.iter_mut().enumerate() {
                q[3..].fill(0.);
                q[3+j] = -1.;
            }
        }
        for t in TIERS {
            let mut b = vec![0;t.len()];
            pack(&f,a,t,&mut b).unwrap();
            let (_,decoded) = unpack(&b,a).unwrap();
            println!("{i},{t:?},{},{},{},{},{}",hex(&a.announce().unwrap()),
                     hex(&a.receipt()),hex(&f.raw()),hex(&b),hex(&decoded.raw()));
        }
    }
}

const N: usize = 100_000;
fn sweep(remote: bool,t: Tier) {
    let mut g = Generator(0x5eed);
    let mut pos: [Vec<f64>;3] = std::array::from_fn(|_|Vec::with_capacity(N));
    let mut ang: [Vec<f64>;3] = std::array::from_fn(|_|Vec::with_capacity(N));
    let mut peak = [0f64;3];
    let mut decimal = [0f64;3];
    let mut buf = [0u8;54];
    let limit = angle_bound(t);
    for i in 0..N {
        let (sample,anchor)=g.sample(i as u64,remote);
        let a = Anchor::parse(&anchor.announce().unwrap()).unwrap();
        assert_eq!(a,anchor);
        let raw = sample.raw();
        let f = Frame::read(&raw).unwrap();
        let b = &mut buf[..t.len()];
        pack(&f,a,t,b).unwrap();
        let (tier,w) = unpack(b,a).unwrap();
        let mut temp = [0u8;54];
        pack_fast(&f,a,t,&mut temp[..t.len()]).unwrap();
        assert_eq!(&temp[..t.len()],b);
        let (tier2,w2) = unpack_fast(b,a).unwrap();
        assert_eq!((tier2,w2.raw()),(tier,w.raw()));
        assert_eq!((t,f.seq,f.micros),(tier,w.seq,w.micros));
        for j in 0..3 {
            let (p,r) = error(&f.parts[j],&w.parts[j]);
            pos[j].push(p);
            ang[j].push(r);
            assert!(r<=limit);
            for k in 0..3 {
                let delta = (f64::from(f.parts[j][k])-f64::from(w.parts[j][k])).abs()*1000.;
                peak[j] = peak[j].max(delta);
                let x = f64::from(f.parts[j][k]);
                let scale = f64::from(t.bins())*250./256.;
                let old = (((x*scale).floor()+0.5)/scale) as f32;
                decimal[j] = decimal[j].max((x-f64::from(old)).abs()*1000.);
                assert!(delta<=500./f64::from(t.bins()));
            }
        }
    }
    for j in 0..3 {
        let part = ["head","left","right"][j];
        let group = if remote {"far"} else {"near"};
        print!("{group},{t:?},{part},{},{N},{:.8},{:.8}",t.len(),decimal[j],peak[j]);
        for v in [&mut pos[j],&mut ang[j]] {
            v.sort_unstable_by(f64::total_cmp);
            for p in [50,95,100] { print!(",{:.7}",v[p*N/100-1]) }
        }
        println!(",{limit:.7}");
    }
}

fn bench() {
    use std::hint::black_box;
    use std::time::Instant;
    let mut g = Generator(0x5eed);
    let inputs: Vec<_> = (0..N).map(|i|g.sample(i as u64,false)).collect();
    let mut encoded = vec![[0u8;50];N];
    for ((f,a),out) in inputs.iter().zip(encoded.iter_mut()) {
        pack(f,*a,Tier::B,out).unwrap();
        let mut alt = [0;50];
        pack_fast(f,*a,Tier::B,&mut alt).unwrap();
        assert_eq!(out,&alt);
        assert_eq!(unpack(out,*a).unwrap().1.raw(),unpack_fast(out,*a).unwrap().1.raw());
    }
    println!("trial,fast,count,pack_ns,unpack_ns");
    for i in 0..8 {
        for alt in [i%2,1-i%2] {
            let encoder = if alt==0 {pack} else {pack_fast};
            let decoder = if alt==0 {unpack} else {unpack_fast};
            let start = Instant::now();
            for ((f,a),out) in inputs.iter().zip(encoded.iter_mut()) {
                encoder(black_box(f),*a,Tier::B,black_box(out)).unwrap();
            }
            let mid = Instant::now();
            for ((_,a),b) in inputs.iter().zip(&encoded) {
                black_box(decoder(black_box(b),*a).unwrap());
            }
            let end = Instant::now();
            println!("{i},{alt},{N},{},{}",(mid-start).as_nanos(),(end-mid).as_nanos());
        }
    }
}

fn main() {
    if std::env::args().nth(1).as_deref()==Some("--bench") {return bench()}
    if std::env::args().nth(1).as_deref()==Some("--vectors") {return vectors()}
    println!("group,tier,part,bytes,n,decimal_max_mm,axis_max_mm,p50_mm,p95_mm,max_mm,p50_deg,p95_deg,max_deg,bound_deg");
    for far in [false,true] {
        for t in TIERS {sweep(far,t)}
    }
}
