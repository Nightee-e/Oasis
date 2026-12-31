//! One pre-agreed exchange from the initial calendar. All indices are zero based.

const H: usize = 500_000;
const G: usize = 1250;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct Edge(usize, usize); // left region and immutable group ID

impl Edge {
    fn right(self) -> usize {
        (self.0 + self.1) % H
    }

    // Partition each phase into blocks of five followed by blocks of three.
    fn assignment(self) -> (usize, usize) {
        let Edge(s, g) = self;
        let (p, k) = (g % 4, g / 4);
        let (five, high) = if p < 2 { (41, 77) } else { (42, 76) };
        let (block, center, first) = if k < 5 * five {
            let b = k / 5;
            (b, 5 * b + 2, high + 4 * b)
        } else {
            let b = (k - 5 * five) / 3;
            (five + b, 5 * five + 3 * b + 1, high + 4 * five + 2 * b)
        };
        let rank = if k == center {
            block
        } else {
            let d = k.abs_diff(center);
            let forward = s & (4 * d) == 0;
            first + 2 * (d - 1) + usize::from((k > center) != forward)
        };
        (p + 4 * center, p + 4 * rank)
    }

    fn slot(self) -> usize {
        self.assignment().1
    }

    fn exchange(self) -> Option<[Edge; 4]> {
        let c = self.assignment().0;
        if self.1 == c {
            return None;
        }
        let t = (self.0 + self.1 + H - c) % H;
        Some([self, Edge(t, 2 * c - self.1), Edge(self.0, c), Edge(t, c)])
    }
}

fn lookup(id: u64) -> Option<(Edge, u64)> {
    if id >= 10_000_000_000 {
        return None;
    }
    let r = (id / 10000) as usize;
    let g = (id % 10000) as usize / 8;
    let edge = Edge(if r < H { r } else { (r - g) % H }, g);
    let other = if r < H { H + edge.right() } else { edge.0 };
    Some((edge, other as u64 * 10000 + id % 10000))
}

fn audit() {
    let mut out = [0; G];
    let mut incoming = [0; G];
    let mut low = 0;
    for s in 0..H {
        for g in 0..G {
            let a = Edge(s, g);
            let b = Edge((s + H - g) % H, g);
            let (i, j) = (a.slot(), b.slot());
            assert!(out[i] <= s && incoming[j] <= s);
            out[i] = s + 1;
            incoming[j] = s + 1;
            if let Some([_, y, u, v]) = a.exchange() {
                assert!(i >= 306 && i == y.slot() && u.slot() < 306 && u.slot() == v.slot());
                assert!(a.right() == v.right() && y.right() == u.right());
                low += 1;
            }
        }
    }
    assert_eq!(low, H * 944);
    println!(
        "group pairs {} high {} individually swappable {}",
        H * G,
        H * 306,
        low
    );
}

fn main() {
    let Some(id) = std::env::args().nth(1) else {
        return audit();
    };
    let (edge, partner) = id
        .parse()
        .ok()
        .and_then(lookup)
        .expect("position in 0..10000000000");
    println!("partner {partner}, group {}, slot {}", edge.1, edge.slot());
    if let Some(edges) = edge.exchange() {
        println!("left,right,group,old_slot,new_slot");
        for (k, e) in edges.iter().enumerate() {
            println!(
                "{},{},{},{},{}",
                e.0,
                H + e.right(),
                e.1,
                e.slot(),
                edges[k ^ 2].slot()
            );
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn slot_permutations_and_four_cycles() {
        // All routing decisions repeat every 16 left regions, including the seam.
        for s in (0..16).chain(H - 16..H) {
            let mut out = [false; G];
            let mut incoming = [false; G];
            for g in 0..G {
                let a = Edge(s, g);
                let b = Edge((H + s - g) % H, g);
                assert_eq!(b.right(), s);
                out[a.slot()] = true;
                incoming[b.slot()] = true;
                assert_eq!(a.slot() % 4, g % 4);
                if let Some([x, y, u, v]) = a.exchange() {
                    assert_eq!(x, a);
                    assert_eq!(x.slot(), y.slot());
                    assert_eq!(u.slot(), v.slot());
                    assert!(x.slot() >= 306 && u.slot() < 306);
                    assert_eq!(x.slot() % 4, u.slot() % 4);
                    assert_ne!(x.0, y.0);
                    assert_ne!(x.right(), y.right());
                    assert_eq!((x.0, y.0), (u.0, v.0));
                    assert_eq!((x.right(), y.right()), (v.right(), u.right()));
                } else {
                    assert!(a.slot() < 306);
                }
            }
            assert!(out.iter().chain(&incoming).all(|&hit| hit));
        }
    }

    #[test]
    fn both_partners_see_the_same_four_edges() {
        for id in [0, 7, 8, 64, 4_999_999_999, 5_000_000_000, 9_999_999_999] {
            let (edge, partner) = lookup(id).unwrap();
            assert_eq!(lookup(partner), Some((edge, id)));
        }
        assert_eq!(lookup(10_000_000_000), None);
    }
}
