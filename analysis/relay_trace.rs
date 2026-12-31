//! Local conformance driver. Input is one compiled reservation table.
mod relay_cursor;
use relay_cursor::{Cursor, Event, Program, Relay};
use std::io::{self, Read, Write};

fn main() -> io::Result<()> {
    let mut bytes = Vec::new();
    io::stdin().take(524_371).read_to_end(&mut bytes)?;
    let p = Program::load(&bytes).map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
    let rate = p.min_bytes_per_second();
    let debt = p.max_initial_debt_ns();
    assert!(p.begin(rate - 1, 0).is_err());
    assert!(p.begin(rate, debt + 1).is_err());
    let mut out = io::BufWriter::new(io::stdout().lock());
    writeln!(
        out,
        "{} {} {} {}",
        p.target(),
        rate,
        debt,
        std::mem::size_of::<Cursor>()
    )?;
    for index in 0..33 {
        let mut c = p.begin(rate, debt).unwrap();
        assert!(p.observe(&mut c, 84, None).is_err());
        let mut checked = 0;
        loop {
            match p.peek(&c) {
                Event::CheckNotice(tick) => {
                    assert_eq!(tick, 84 + checked);
                    checked += 1;
                    assert_eq!(p.take(&mut c), None);
                    assert!(p.observe(&mut c, tick - 1, None).is_err());
                    let notice = if index > 0 && tick == 84 + (index - 1) / 2 {
                        Some(if index % 2 == 1 { Relay::A } else { Relay::B })
                    } else {
                        None
                    };
                    p.observe(&mut c, tick, notice).unwrap();
                    assert!(p.observe(&mut c, tick, None).is_err());
                }
                Event::Reserve(t) => {
                    assert_eq!(p.take(&mut c), Some(t));
                    let action = u8::from(t.relay == Relay::B) + 2 * u8::from(!t.send);
                    writeln!(out, "{} {} {} {}", index, t.at_ns, t.generation, action)?;
                }
                Event::End => break,
                Event::WrongProgram => panic!("wrong table"),
            }
        }
        assert_eq!(checked, if index == 0 { 16 } else { 1 + (index - 1) / 2 });
    }
    out.flush()
}
