//! QUIC DATAGRAM benchmark over the very same connected, TTL-one UDP socket.
//! No discovery, trust-store changes, certificate files, or address migration.
use super::*;
use quinn::udp::{RecvMeta, Transmit};
use quinn::{AsyncUdpSocket, ClientConfig, Connection, Endpoint, ServerConfig, UdpPoller};
use rustls::pki_types::{CertificateDer, PrivatePkcs8KeyDer};
use std::{future::Future, sync::Mutex};
use std::{
    io::IoSliceMut,
    net::SocketAddr,
    pin::Pin,
    sync::Arc,
    task::{ready, Context, Poll},
};
use tokio::{io::ReadBuf, time::timeout};

#[cfg(test)]
#[derive(Debug, Default)]
pub(super) struct Trace {
    pending: Option<(Instant, u32)>,
    pub(super) rows: Vec<(Instant, Instant, u32)>,
}

#[cfg(test)]
impl Trace {
    // One connected socket per link end. Quinn retries the same Transmit on WouldBlock.
    fn attempt(&mut self, now: Instant, size: u32) {
        let (_, expected) = self.pending.get_or_insert((now, size));
        assert_eq!(*expected, size);
    }

    fn sent(&mut self, now: Instant) {
        let (first, size) = self.pending.take().unwrap();
        self.rows.push((first, now, size));
    }
}

#[cfg(test)]
type Tap = Arc<Mutex<Trace>>;

#[derive(Debug)]
struct Fixed {
    io: tokio::net::UdpSocket,
    peer: SocketAddr,
    budget: Option<Arc<governor::DefaultDirectRateLimiter>>,
    ready: Mutex<Instant>,
    emitted: Arc<AtomicU64>,
    #[cfg(test)]
    tap: Option<Tap>,
}
#[derive(Debug)]
struct Writer(Arc<Fixed>, Option<Pin<Box<tokio::time::Sleep>>>);
impl UdpPoller for Writer {
    fn poll_writable(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        if self.0.budget.is_some() {
            let at = *self.0.ready.lock().unwrap();
            if at > Instant::now() {
                let sleep = self
                    .1
                    .get_or_insert_with(|| Box::pin(tokio::time::sleep_until(at.into())));
                if sleep.deadline() != at.into() {
                    sleep.as_mut().reset(at.into())
                }
                ready!(sleep.as_mut().poll(cx));
            }
        }
        self.0.io.poll_send_ready(cx)
    }
}
impl AsyncUdpSocket for Fixed {
    fn create_io_poller(self: Arc<Self>) -> Pin<Box<dyn UdpPoller>> {
        Box::pin(Writer(self, None))
    }
    fn try_send(&self, t: &Transmit<'_>) -> io::Result<()> {
        if t.destination != self.peer || t.segment_size.is_some() {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let size = std::num::NonZeroU32::new(t.contents.len() as u32 + 28).unwrap();
        #[cfg(test)]
        if let Some(tap) = &self.tap {
            tap.lock().unwrap().attempt(Instant::now(), size.get());
        }
        if let Some(budget) = &self.budget {
            match budget.check_n(size) {
                Ok(Ok(())) => {}
                Ok(Err(later)) => {
                    *self.ready.lock().unwrap() = later.earliest_possible();
                    return Err(io::ErrorKind::WouldBlock.into());
                }
                Err(_) => return Err(io::ErrorKind::InvalidInput.into()),
            }
        }
        if self.io.try_send(t.contents)? != t.contents.len() {
            return Err(io::ErrorKind::WriteZero.into());
        }
        #[cfg(test)]
        if let Some(tap) = &self.tap {
            tap.lock().unwrap().sent(Instant::now());
        }
        if self.budget.is_some() {
            self.emitted.fetch_add(size.get().into(), Ordering::Relaxed);
        }
        Ok(())
    }
    fn poll_recv(
        &self,
        cx: &mut Context<'_>,
        bufs: &mut [IoSliceMut<'_>],
        meta: &mut [RecvMeta],
    ) -> Poll<io::Result<usize>> {
        let mut b = ReadBuf::new(&mut bufs[0]);
        ready!(self.io.poll_recv(cx, &mut b))?;
        let n = b.filled().len();
        meta[0] = RecvMeta {
            addr: self.peer,
            len: n,
            stride: n,
            ecn: None,
            dst_ip: None,
        };
        Poll::Ready(Ok(1))
    }
    fn local_addr(&self) -> io::Result<SocketAddr> {
        self.io.local_addr()
    }
}

struct Datagrams {
    emitted: Arc<AtomicU64>,
    conn: Connection,
    handle: tokio::runtime::Handle,
}
impl Channel for Datagrams {
    fn wire(&self) -> u64 {
        self.emitted.load(Ordering::Relaxed)
    }
    fn send(&self, p: &[u8]) -> bool {
        self.conn.send_datagram(Vec::from(p).into()).is_ok()
    }
    fn recv(&self, buf: &mut [u8]) -> Option<usize> {
        let read = self.handle.block_on(async {
            timeout(Duration::from_millis(40), self.conn.read_datagram()).await
        });
        match read {
            Ok(Ok(p)) if p.len() <= buf.len() => {
                buf[..p.len()].copy_from_slice(&p);
                Some(p.len())
            }
            Ok(Err(_)) => {
                thread::sleep(Duration::from_millis(10));
                None
            }
            _ => None,
        }
    }
}

// Only the public DER crosses the wire, authenticated under the per-trial key.
// The client trusts it for this connection only. All subsequent application
// datagrams retain the same run/role authentication used by the UDP trial.
enum Role {
    Server(ServerConfig),
    Client(ClientConfig),
}
fn negotiate(socket: &UdpSocket, auth: &Auth) -> Result<Role> {
    let begin = Instant::now();
    let mut buf = [0; 1400];
    let deadline = Duration::from_secs(110);
    if auth.who == 0 {
        let cert = rcgen::generate_simple_self_signed(vec!["localhost".into()])
            .map_err(|_| "certificate")?;
        let msg = auth.seal(b'C', 0, cert.cert.der());
        let key = PrivatePkcs8KeyDer::from(cert.key_pair.serialize_der());
        let mut server = ServerConfig::with_single_cert(vec![cert.cert.der().clone()], key.into())
            .map_err(|_| "server")?;
        server.migration(false);
        let mut offered = false;
        while begin.elapsed() < deadline {
            let Some(n) = Channel::recv(socket, &mut buf) else {
                continue;
            };
            match auth.read(&buf[..n]) {
                Some((b'P', 0, [])) => {
                    for _ in 0..3 {
                        let _ = socket.send(&msg);
                    }
                    offered = true;
                }
                Some((b'K', 0, [])) if offered => return Ok(Role::Server(server)),
                _ => {}
            }
        }
    } else {
        let probe = auth.seal(b'P', 0, &[]);
        let mut next = Duration::ZERO;
        while begin.elapsed() < deadline {
            if begin.elapsed() >= next {
                let _ = socket.send(&probe);
                next = begin.elapsed() + Duration::from_millis(250);
            }
            let Some(n) = Channel::recv(socket, &mut buf) else {
                continue;
            };
            if let Some((b'C', 0, der)) = auth.read(&buf[..n]) {
                let mut roots = rustls::RootCertStore::empty();
                roots
                    .add(CertificateDer::from(der.to_vec()))
                    .map_err(|_| "pin")?;
                let client =
                    ClientConfig::with_root_certificates(Arc::new(roots)).map_err(|_| "client")?;
                let ack = auth.seal(b'K', 0, &[]);
                for _ in 0..3 {
                    let _ = socket.send(&ack);
                    thread::sleep(Duration::from_millis(20));
                }
                return Ok(Role::Client(client));
            }
        }
    }
    Err("preface timeout")
}

async fn connect(
    socket: UdpSocket,
    role: Role,
    emitted: Arc<AtomicU64>,
    budget: Option<Arc<governor::DefaultDirectRateLimiter>>,
    #[cfg(test)] mode: u8,
    #[cfg(test)] tap: Option<Tap>,
) -> Result<(Endpoint, Connection)> {
    let peer = socket.peer_addr().map_err(|_| "peer")?;
    socket.set_read_timeout(None).map_err(|_| "timeout")?;
    socket.set_nonblocking(true).map_err(|_| "nonblocking")?;
    let fixed = Fixed {
        emitted,
        budget,
        #[cfg(test)]
        tap,
        ready: Mutex::new(Instant::now()),
        io: tokio::net::UdpSocket::from_std(socket).map_err(|_| "tokio")?,
        peer,
    };
    #[cfg(test)]
    let role = if mode == b'B' {
        let mut transport = quinn::TransportConfig::default();
        transport.datagram_send_buffer_size(1024);
        let mut role = role;
        match &mut role {
            Role::Server(s) => {
                s.transport_config(Arc::new(transport));
            }
            Role::Client(c) => {
                c.transport_config(Arc::new(transport));
            }
        }
        role
    } else {
        role
    };
    let (server, client) = match role {
        Role::Server(s) => (Some(s), None),
        Role::Client(c) => (None, Some(c)),
    };
    let ep = Endpoint::new_with_abstract_socket(
        Default::default(),
        server,
        Arc::new(fixed),
        Arc::new(quinn::TokioRuntime),
    )
    .map_err(|_| "endpoint")?;
    let conn = timeout(Duration::from_secs(15), async {
        let link = if let Some(client) = client {
            ep.connect_with(client, peer, "localhost")
                .map_err(|_| "connect")?
        } else {
            let incoming = ep.accept().await.ok_or("accept")?;
            if incoming.remote_address() != peer {
                return Err("wrong endpoint");
            }
            incoming.accept().map_err(|_| "accept")?
        };
        link.await.map_err(|_| "handshake")
    })
    .await
    .map_err(|_| "QUIC timeout")??;
    if conn.remote_address() != peer || conn.max_datagram_size().unwrap_or_default() < 450 {
        return Err("negotiation");
    }
    Ok((ep, conn))
}

fn with_channel(
    socket: UdpSocket,
    auth: &Auth,
    exercise: impl FnOnce(&dyn Channel, &Auth) -> Result<()>,
) -> Result<()> {
    let role = negotiate(&socket, auth)?;
    let rt = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(2)
        .enable_all()
        .build()
        .map_err(|_| "runtime")?;
    let emitted = Arc::new(AtomicU64::new(0));
    let budget = matches!(auth.mode, b'L' | b'B').then(|| {
        Arc::new(governor::RateLimiter::direct(limit::quota(limit::rate(
            auth.run,
        ))))
    });
    let (endpoint, conn) = rt.block_on(connect(
        socket,
        role,
        emitted.clone(),
        budget,
        #[cfg(test)]
        auth.mode,
        #[cfg(test)]
        None,
    ))?;
    let q = Datagrams {
        emitted,
        conn,
        handle: rt.handle().clone(),
    };
    let result = exercise(&q, auth);
    endpoint.close(0u32.into(), b"done");
    result
}
pub(super) fn trial(socket: UdpSocket, auth: &Auth) -> Result<()> {
    if auth.mode == b'L' {
        with_channel(socket, auth, limit::run)
    } else {
        with_channel(socket, auth, super::run)
    }
}

#[cfg(test)]
pub(super) async fn local_link(
    auth: &[Auth; 2],
    caps: [&Arc<governor::DefaultDirectRateLimiter>; 2],
    wire: [&Arc<AtomicU64>; 2],
    [left_tap, right_tap]: [Option<Tap>; 2],
) -> Result<[(Endpoint, Connection); 2]> {
    let (a, b) = tests::local_pair();
    let (left, right) = thread::scope(|s| {
        let left = s.spawn(|| negotiate(&a, &auth[0]));
        let right = negotiate(&b, &auth[1]);
        (left.join().unwrap(), right)
    });
    let (left, right) = (left?, right?);
    let (x, y) = tokio::try_join!(
        connect(
            a,
            left,
            wire[0].clone(),
            Some(caps[0].clone()),
            auth[0].mode,
            left_tap
        ),
        connect(
            b,
            right,
            wire[1].clone(),
            Some(caps[1].clone()),
            auth[1].mode,
            right_tap
        )
    )?;
    Ok([x, y])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retries_share_one_observation() {
        let mut trace = Trace::default();
        let t = Instant::now();
        trace.attempt(t, 512);
        trace.attempt(t + Duration::from_millis(5), 512);
        trace.sent(t + Duration::from_millis(6));
        trace.attempt(t + Duration::from_millis(7), 512);
        trace.sent(t + Duration::from_millis(7));
        assert_eq!(
            trace.rows,
            vec![
                (t, t + Duration::from_millis(6), 512),
                (
                    t + Duration::from_millis(7),
                    t + Duration::from_millis(7),
                    512
                )
            ]
        );
    }

    pub(super) fn local_pair() -> (UdpSocket, UdpSocket) {
        let make = || UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let (a, b) = (make(), make());
        for (x, y) in [(&a, &b), (&b, &a)] {
            x.connect(y.local_addr().unwrap()).unwrap();
            x.set_read_timeout(Some(Duration::from_millis(40))).unwrap();
        }
        (a, b)
    }

    #[test]
    #[ignore = "37 seconds of two-way QUIC traffic on loopback"]
    fn shaped_loopback() {
        local_shaped(b'L', limit::run)
    }

    #[test]
    #[ignore = "37 seconds of mixed QUIC traffic with a 1 KiB send buffer"]
    fn bounded_queue_loopback() {
        local_shaped(b'B', limit::run)
    }

    #[test]
    #[ignore = "74 seconds of isolated stage and pose traffic on loopback"]
    fn isolated_loopback() {
        local_shaped(b'L', |ch, auth| limit::isolated(ch, auth, false));
        local_shaped(b'L', |ch, auth| limit::isolated(ch, auth, true));
    }

    fn local_shaped(mode: u8, exercise: fn(&dyn Channel, &Auth) -> Result<()>) {
        let (a, b) = local_pair();
        let check = |who, socket| {
            with_channel(
                socket,
                &Auth {
                    key: hmac::Key::new(hmac::HMAC_SHA256, &[19; 32]),
                    mode,
                    run: 9,
                    who,
                },
                exercise,
            )
            .unwrap()
        };
        thread::scope(|s| {
            s.spawn(|| check(0, a));
            s.spawn(|| check(1, b));
        });
    }

    #[test]
    fn two_local_endpoints() {
        let (a, b) = local_pair();
        let arrived = AtomicU64::new(0);
        let check = |who, socket| {
            let auth = Auth {
                key: hmac::Key::new(hmac::HMAC_SHA256, &[17; 32]),
                mode: b'Q',
                run: 2,
                who,
            };
            with_channel(socket, &auth, |channel, auth| {
                let slot = schedule()[0];
                assert!(channel.send(&auth.seal(b'D', 0, &encode(slot))));
                let mut buf = [0; 1024];
                let n = (0..50)
                    .find_map(|_| channel.recv(&mut buf))
                    .ok_or("no frame")?;
                let (kind, index, payload) = auth.read(&buf[..n]).ok_or("frame auth")?;
                if kind != b'D' || index != 0 || !decode(slot, payload) {
                    return Err("decode");
                }
                arrived.fetch_add(1, Ordering::SeqCst);
                let now = Instant::now();
                while arrived.load(Ordering::SeqCst) < 2 && now.elapsed() < Duration::from_secs(3) {
                    thread::sleep(Duration::from_millis(2));
                }
                Ok(())
            })
            .unwrap()
        };
        thread::scope(|scope| {
            scope.spawn(|| check(0, a));
            scope.spawn(|| check(1, b));
        });
    }
}
