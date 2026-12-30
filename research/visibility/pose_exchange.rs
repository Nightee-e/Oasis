//! Offline cross-platform fixture. Each line is an actual 412-byte test datagram in hex.
#[allow(dead_code)]
mod frame_udp;
use frame_udp::frame_codec::Frame;
use std::{env, fmt::Write, fs};

const CASES: [(usize, usize); 3] = [(0, 0), (44, 617), (89, 1249)];
type Batch = [Frame; 8];

fn samples() -> Vec<Batch> {
    CASES
        .map(|(tick, g)| std::array::from_fn(|k| frame_udp::sample((tick * 1250 + g) * 8 + k, 90)))
        .to_vec()
}

fn encode(rows: &[Batch], fast: bool) -> String {
    let mut out = String::new();
    for ((tick, g), row) in CASES.into_iter().zip(rows) {
        let mut raw = vec![row[0]; (g + 1) * 8];
        raw[g * 8..].copy_from_slice(row);
        let mut bytes = [0; 412];
        frame_udp::write(&mut bytes, g, 50, &raw, fast);
        bytes[8..12].copy_from_slice(&(tick as u32).to_le_bytes());
        for byte in bytes {
            write!(out, "{byte:02x}").unwrap();
        }
        out.push('\n');
    }
    out
}

fn matches(a: &Frame, b: &Frame) -> bool {
    a.seq == b.seq
        && a.micros == b.micros
        && a.parts.iter().zip(&b.parts).all(|(x, y)| {
            let dot: f64 = (3..7).map(|k| f64::from(x[k]) * f64::from(y[k])).sum();
            dot.abs() > 0.999998 && (0..3).all(|k| (x[k] - y[k]).abs() <= 1. / 1024.)
        })
}

fn decode(text: &str, expected: &[Batch]) -> Option<Vec<Batch>> {
    let mut lines = text.lines();
    let mut rows = Vec::new();
    for ((tick, g), row) in CASES.into_iter().zip(expected) {
        let line = lines.next()?;
        if line.len() != 824 || !line.bytes().all(|b| b.is_ascii_hexdigit()) {
            return None;
        }
        let mut bytes = [0; 412];
        for (k, v) in bytes.iter_mut().enumerate() {
            *v = u8::from_str_radix(&line[k * 2..k * 2 + 2], 16).ok()?;
        }
        let (i, decoded) = frame_udp::read(&bytes, 90, 50, false)?;
        if i != tick * 1250 + g
            || frame_udp::read(&bytes, 90, 50, true)? != (i, decoded)
            || !row.iter().zip(&decoded).all(|(a, b)| matches(a, b))
        {
            return None;
        }
        rows.push(decoded);
    }
    lines.next().is_none().then_some(rows)
}

fn translated(offer: &str) -> Option<Vec<Batch>> {
    let mut rows = decode(offer, &samples())?;
    for f in rows.iter_mut().flatten() {
        for part in &mut f.parts {
            part[0] += 0.125;
        }
    }
    Some(rows)
}

fn answer(offer: &str) -> Option<String> {
    Some(encode(&translated(offer)?, false))
}
fn check(offer: &str, reply: &str) -> bool {
    translated(offer)
        .and_then(|rows| decode(reply, &rows))
        .is_some()
}

fn main() {
    let args: Vec<_> = env::args().skip(1).collect();
    let read = |p: &String| fs::read_to_string(p).unwrap();
    match args.as_slice() {
        [op] if op == "offer" => print!("{}", encode(&samples(), true)),
        [op, p] if op == "answer" => print!("{}", answer(&read(p)).expect("invalid offer")),
        [op, p, q] if op == "check" => {
            assert!(check(&read(p), &read(q)), "invalid exchange");
            println!("verified 3 packet pairs, 24 poses, 72 translated parts, both decoders");
        }
        _ => panic!("offer | answer offer.hex | check offer.hex reply.hex"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exchange_requires_transformed_reply() {
        let offer = encode(&samples(), true);
        let reply = answer(&offer).unwrap();
        assert!(check(&offer, &reply));
        assert!(!check(&offer, &offer));
        assert!(answer(&reply).is_none());
        let mut rows = decode(&offer, &samples()).unwrap();
        rows[1][7].micros += 1;
        assert!(answer(&encode(&rows, true)).is_none());
    }

    #[test]
    fn require_all_packets_in_order() {
        let offer = encode(&samples(), true);
        let first = offer.lines().next().unwrap();
        assert!(answer(&offer[2..]).is_none());
        assert!(answer(&format!("{offer}{first}\n")).is_none());
        assert!(answer(&offer.lines().rev().collect::<Vec<_>>().join("\n")).is_none());
        assert!(answer(&offer.replacen("4f46", "4e46", 1)).is_none());
    }
}
