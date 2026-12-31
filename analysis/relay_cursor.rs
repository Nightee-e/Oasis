//! Read a locally generated relay_program.py witness. No allocation or I/O.
//! One epoch per cursor. All times are planned offsets, never clock readings.
const HEAD: usize = 16;
const START: usize = HEAD + 33 * 2;
const STEP: u32 = 25_000_000;
const FIRST: u8 = 84;
const LAST: u8 = 99;

#[derive(Debug, Copy, Clone, PartialEq, Eq)]
pub enum Relay {
    A,
    B,
}

#[derive(Debug, Copy, Clone, PartialEq, Eq)]
pub struct Ticket {
    pub at_ns: u32,
    pub generation: u8,
    pub relay: Relay,
    pub send: bool,
}

#[derive(Debug, Copy, Clone, PartialEq, Eq)]
pub enum Event {
    CheckNotice(u8),
    Reserve(Ticket),
    End,
    WrongProgram,
}

#[derive(Debug)]
pub struct Program<'a> {
    table: &'a [u8],
}

/// Cursor state only. The caller binds this to one Program for the epoch.
#[derive(Debug)]
pub struct Cursor {
    next: u16,
    check: u8,
    target: u8,
}

fn short(data: &[u8], at: usize) -> u16 {
    u16::from_be_bytes(data[at..at + 2].try_into().unwrap())
}
fn number(data: &[u8], at: usize) -> u32 {
    u32::from_be_bytes(data[at..at + 4].try_into().unwrap())
}

impl<'a> Program<'a> {
    /// Structural checks only. Use a trusted, verified local table for policy.
    pub fn load(table: &'a [u8]) -> Result<Self, &'static str> {
        if table.len() < START
            || (table.len() - START) % 8 != 0
            || &table[..4] != b"ORP1"
            || table[4] > 2
            || table[5..8] != [0; 3]
            || number(table, 8) == 0
        {
            return Err("invalid header");
        }
        let n = (table.len() - START) / 8;
        if n == 0 || n > u16::MAX as usize {
            return Err("node count");
        }
        let p = Self { table };
        for i in 1..=n as u16 {
            let pos = p.pos(i);
            let (ticket, next) = p.node(i);
            if ticket.generation >= 160 {
                return Err("generation");
            }
            let release = u32::from(ticket.generation) * STEP;
            if table[pos + 5] > 3
                || ticket.at_ns < release
                || ticket.at_ns >= 4_000_000_000
                || ticket.at_ns - release > 40_000_000
                || next >= i
                || (next != 0 && p.node(next).0.at_ns < ticket.at_ns)
            {
                return Err("bad ticket or backward time");
            }
        }
        for branch in 0..33 {
            let index = p.head(branch);
            if index == 0 || usize::from(index) > n {
                return Err("bad entry point");
            }
            let start = p.node(index).0.at_ns;
            if branch == 0 && start != 0
                || branch != 0 && start < (u32::from(FIRST) + (branch as u32 - 1) / 2) * STEP
            {
                return Err("early branch");
            }
        }
        Ok(p)
    }

    pub fn target(&self) -> u8 {
        self.table[4]
    }
    pub fn min_bytes_per_second(&self) -> u32 {
        number(self.table, 8)
    }
    pub fn max_initial_debt_ns(&self) -> u32 {
        number(self.table, 12)
    }
    fn head(&self, branch: usize) -> u16 {
        short(self.table, HEAD + 2 * branch)
    }
    fn pos(&self, i: u16) -> usize {
        START + (usize::from(i) - 1) * 8
    }
    fn node(&self, i: u16) -> (Ticket, u16) {
        let at = self.pos(i);
        let kind = self.table[at + 5];
        (
            Ticket {
                at_ns: number(self.table, at),
                generation: self.table[at + 4],
                relay: if kind & 1 == 0 { Relay::A } else { Relay::B },
                send: kind & 2 == 0,
            },
            short(self.table, at + 6),
        )
    }

    pub fn begin(
        &self,
        available_bytes_per_sec: u32,
        debt_ns: u32,
    ) -> Result<Cursor, &'static str> {
        if available_bytes_per_sec < self.min_bytes_per_second()
            || debt_ns > self.max_initial_debt_ns()
        {
            return Err("unadmitted rate or debt");
        }
        Ok(Cursor {
            next: self.head(0),
            check: FIRST,
            target: self.target(),
        })
    }

    pub fn peek(&self, c: &Cursor) -> Event {
        if self.target() != c.target || usize::from(c.next) > (self.table.len() - START) / 8 {
            return Event::WrongProgram;
        }
        let ticket = if c.next == 0 {
            None
        } else {
            Some(self.node(c.next).0)
        };
        if c.check <= LAST && ticket.map_or(true, |t| u32::from(c.check) * STEP <= t.at_ns) {
            return Event::CheckNotice(c.check);
        }
        ticket.map_or(Event::End, Event::Reserve)
    }

    /// Consume one reservation, including a muted copy. Never skip a notice.
    pub fn take(&self, c: &mut Cursor) -> Option<Ticket> {
        if let Event::Reserve(t) = self.peek(c) {
            c.next = self.node(c.next).1;
            Some(t)
        } else {
            None
        }
    }

    /// Call only at the returned check generation, before equal-time sends.
    pub fn observe(
        &self,
        c: &mut Cursor,
        tick: u8,
        failed: Option<Relay>,
    ) -> Result<(), &'static str> {
        if self.peek(c) != Event::CheckNotice(tick) {
            return Err("not a pending notice");
        }
        if let Some(bad) = failed {
            let branch = 1 + 2 * usize::from(tick - FIRST) + usize::from(bad == Relay::B);
            c.next = self.head(branch);
            c.check = LAST + 1;
        } else {
            c.check += 1;
        }
        Ok(())
    }
}
