//! Bounded packet dispatcher for a single egress. No sockets or runtime dependency.
//! Submit ready batches only. Times are absolute on one caller-selected monotonic
//! clock. A key can index an external fan-out list; packets keep their ordinal.
//! Already overdue items are visible to the caller, never silently removed.

use std::cmp::Ordering;
use std::collections::BinaryHeap;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Batch<K> {
    pub key: K,
    pub deadline: u64,
    pub bytes: u32,
    pub count: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Packet<K> {
    pub key: K,
    pub deadline: u64,
    pub bytes: u32,
    pub index: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Reject {
    Empty,
    NoBatchSpace,
    NoPacketSpace,
    NoByteSpace,
    SequenceExhausted,
}

struct Ready<K> {
    batch: Batch<K>,
    order: u64,
    cursor: u32,
}

impl<K> Ord for Ready<K> {
    fn cmp(&self, other: &Self) -> Ordering {
        (other.batch.deadline, other.order).cmp(&(self.batch.deadline, self.order))
    }
}
impl<K> PartialOrd for Ready<K> {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}
impl<K> PartialEq for Ready<K> {
    fn eq(&self, other: &Self) -> bool {
        self.cmp(other) == Ordering::Equal
    }
}
impl<K> Eq for Ready<K> {}

pub struct Egress<K> {
    ready: BinaryHeap<Ready<K>>,
    limits: (usize, u64, u64),
    packets: u64,
    bytes: u64,
    issued: u64,
}

impl<K: Copy> Egress<K> {
    pub fn new(batches: usize, packets: u64, bytes: u64) -> Self {
        Self {
            ready: BinaryHeap::with_capacity(batches),
            limits: (batches, packets, bytes),
            packets: 0,
            bytes: 0,
            issued: 0,
        }
    }

    pub fn buffered(&self) -> (usize, u64, u64) {
        (self.ready.len(), self.packets, self.bytes)
    }

    /// Rejections are atomic. The caller still owns the original batch.
    pub fn submit_ready(&mut self, batch: Batch<K>) -> Result<(), Reject> {
        let count = u64::from(batch.count);
        let bytes = count * u64::from(batch.bytes);
        if count == 0 || bytes == 0 {
            return Err(Reject::Empty);
        }
        if self.ready.len() == self.limits.0 {
            return Err(Reject::NoBatchSpace);
        }
        if count > self.limits.1 - self.packets {
            return Err(Reject::NoPacketSpace);
        }
        if bytes > self.limits.2 - self.bytes {
            return Err(Reject::NoByteSpace);
        }
        let order = self.issued;
        self.issued = order.checked_add(1).ok_or(Reject::SequenceExhausted)?;
        self.ready.push(Ready { batch, order, cursor: 0 });
        self.packets += count;
        self.bytes += bytes;
        Ok(())
    }

    /// Use try_dispatch for real I/O so a failed send cannot lose an item.
    pub fn try_dispatch<E>(&mut self, send: impl FnOnce(Packet<K>) -> Result<(), E>)
        -> Result<Option<Packet<K>>, E>
    {
        if let Some(p) = self.peek() {
            send(p)?;
            Ok(self.commit())
        } else {
            Ok(None)
        }
    }

    /// Inspect the current candidate without removing it.
    pub fn peek(&self) -> Option<Packet<K>> {
        self.ready.peek().map(|r| Packet {
            key: r.batch.key, deadline: r.batch.deadline,
            bytes: r.batch.bytes, index: r.cursor,
        })
    }

    fn commit(&mut self) -> Option<Packet<K>> {
        let packet = self.peek()?;
        let mut head = self.ready.peek_mut()?;
        head.cursor += 1;
        if head.cursor == head.batch.count {
            std::collections::binary_heap::PeekMut::pop(head);
        }
        self.packets -= 1;
        self.bytes -= u64::from(packet.bytes);
        if self.packets == 0 {
            self.issued = 0;
        }
        Some(packet)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn item(key: u8, deadline: u64, count: u32) -> Batch<u8> {
        Batch { key, deadline, bytes: 160, count }
    }
    #[test]
    fn preempt_only_between_packets_and_keep_index() {
        let mut q = Egress::new(3, 5, 800);
        q.submit_ready(item(7, 40, 3)).unwrap();
        assert_eq!(q.commit().unwrap().index, 0);
        q.submit_ready(item(4, 20, 1)).unwrap();
        q.submit_ready(item(1, 40, 2)).unwrap();
        assert_eq!(q.buffered(), (3, 5, 800));
        let pending = q.peek();
        assert_eq!(q.try_dispatch(|_| Err("busy")), Err("busy"));
        assert_eq!(q.peek(), pending);
        assert_eq!(q.buffered(), (3,5,800));
        let mut order = vec![];
        while let Some(p) = q.commit() {
            order.push((p.key, p.index));
        }
        assert_eq!(order, [(4,0), (7,1), (7,2), (1,0), (1,1)]);
        assert_eq!(q.buffered(), (0,0,0));
    }
    #[test]
    fn rejection_keeps_pending_work() {
        let mut q = Egress::new(2, 4, 480);
        assert_eq!(q.submit_ready(item(0, 0, 0)), Err(Reject::Empty));
        q.submit_ready(item(0, 10, 2)).unwrap();
        assert_eq!(q.submit_ready(item(1, 5, 3)), Err(Reject::NoPacketSpace));
        assert_eq!(q.submit_ready(item(1, 5, 2)), Err(Reject::NoByteSpace));
        q.submit_ready(item(2, 20, 1)).unwrap();
        assert_eq!(q.submit_ready(item(3, 4, 1)), Err(Reject::NoBatchSpace));
        assert_eq!(q.buffered(), (2,3,480));
        assert_eq!(q.commit().unwrap().key, 0);
    }
    #[test]
    fn maximum_packet_counts_never_wrap() {
        let mut q = Egress::new(2, u64::MAX, u64::MAX);
        let b = Batch { key: 1, deadline: 0, count: u32::MAX, bytes: u32::MAX };
        q.submit_ready(b).unwrap();
        assert_eq!(q.submit_ready(b), Err(Reject::NoByteSpace));
        assert_eq!(q.commit().unwrap().bytes, u32::MAX);
    }
}
