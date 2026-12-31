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

#[derive(Debug)]
struct Fixed {
    io: tokio::net::UdpSocket,
    peer: SocketAddr,
    budget: Option<Mutex<limit::Bucket>>,
    emitted: Arc<AtomicU64>,
}
#[derive(Debug)]
struct Writer(Arc<Fixed>, Option<Pin<Box<tokio::time::Sleep>>>);
impl UdpPoller for Writer {
    fn poll_writable(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        if let Some(bucket) = &self.0.budget {
            let at = bucket.lock().unwrap().ready;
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
        let size = t.contents.len() as u64 + 28;
        let mut gate = self.budget.as_ref().map(|b| b.lock().unwrap());
        if let Some(bucket) = &mut gate {
            if size > 2048 {
                return Err(io::ErrorKind::InvalidInput.into());
            }
            if !bucket.allow(Instant::now(), size) {
                return Err(io::ErrorKind::WouldBlock.into());
            }
        }
        if self.io.try_send(t.contents)? != t.contents.len() {
            return Err(io::ErrorKind::WriteZero.into());
        }
        if let Some(bucket) = &mut gate {
            bucket.debit(size);
            self.emitted.fetch_add(size, Ordering::Relaxed);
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
    auth: &Auth,
    emitted: Arc<AtomicU64>,
) -> Result<(Endpoint, Connection)> {
    let peer = socket.peer_addr().map_err(|_| "peer")?;
    socket.set_read_timeout(None).map_err(|_| "timeout")?;
    socket.set_nonblocking(true).map_err(|_| "nonblocking")?;
    let fixed = Fixed {
        emitted,
        budget: (auth.mode == b'L').then(|| Mutex::new(limit::Bucket::new(limit::rate(auth.run)))),
        io: tokio::net::UdpSocket::from_std(socket).map_err(|_| "tokio")?,
        peer,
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
    let (endpoint, conn) = rt.block_on(connect(socket, role, auth, emitted.clone()))?;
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
mod tests {
    use super::*;
    fn local_pair() -> (UdpSocket, UdpSocket) {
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
        local_shaped(limit::run)
    }

    #[test]
    #[ignore = "74 seconds of isolated stage and pose traffic on loopback"]
    fn isolated_loopback() {
        local_shaped(|ch, auth| limit::isolated(ch, auth, false));
        local_shaped(|ch, auth| limit::isolated(ch, auth, true));
    }

    fn local_shaped(exercise: fn(&dyn Channel, &Auth) -> Result<()>) {
        let (a, b) = local_pair();
        let check = |who, socket| {
            with_channel(
                socket,
                &Auth {
                    key: hmac::Key::new(hmac::HMAC_SHA256, &[19; 32]),
                    mode: b'L',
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
