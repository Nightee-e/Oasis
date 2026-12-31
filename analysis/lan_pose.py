"""Two agreed LAN endpoints only. Balanced timing comparisons and intentional sender gaps."""
import csv
import hmac
import ipaddress
import json
import socket
import struct
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
NS = 10**9
CLOCK = time.perf_counter_ns


def endpoint(ip,port):
    addr = ipaddress.IPv4Address(ip)
    private = ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")
    if not any(addr in ipaddress.ip_network(net) for net in private) or not 49152<=port<=65535:
        raise ValueError("private address and ephemeral port required")
    return str(addr),port


def samples(role):
    path = HERE.parent/"exchange"/("pose-windows.hex" if role=="win" else "pose-mac.hex")
    frames = [bytes.fromhex(line) for line in path.read_text("ascii").splitlines()]
    assert len(frames)==3 and all(len(p)==412 for p in frames)
    return frames


def schedule():
    with (HERE/"lan-slots.csv").open(encoding="ascii") as f:
        rows = list(csv.DictReader(f))
    full = [int(r["start_ns"]) for r in rows]
    base = [int(r["start_ns"]) for r in rows if r["layer"]=="base"]
    assert len(base)==34 and len(full)==45 and 0<=min(full)<max(full)<NS
    return [(4*k+j)*NS+t for k,seq in enumerate((base,full,[i*NS//90 for i in range(90)]))
            for j in range(4) for t in seq]


def series():
    times = schedule()
    traces = {hz:[t-4*k*NS for t in times if t//(4*NS)==k] for k,hz in enumerate((34,45,90))}
    runs = []
    for rotation in ((34,45,90),(45,90,34),(90,34,45)):
        for hz in rotation:
            modes = ("plain","staged") if len(runs)%4==0 else ("staged","plain")
            runs.extend((hz,mode,traces[hz]) for mode in modes)
    for skip in (1,11,23,90):
        runs.append((90,"mute"+str(skip),traces[90][:135]+traces[90][135+skip:]))
    return runs


def wait_until(target,staged):
    while True:
        left = target-CLOCK()
        if left<=0:
            return
        time.sleep((min(left,1000000) if staged else left)/NS)


def encode(key,role,kind,i=0,payload=b""):
    body = struct.pack("!ccH",role,kind,i)+payload
    return body+hmac.digest(key,body,"sha256")


def read(key,peer,packet,lengths=(36,448)):
    if len(packet) not in lengths:
        return
    body = packet[:-32]
    if not hmac.compare_digest(hmac.digest(key,body,"sha256"),packet[-32:]):
        return
    who,kind,i = struct.unpack("!ccH",body[:4])
    if who==peer:
        return kind,i,body[4:]


def statistics(planned,called,acks,received):
    def pct(values,p):
        return values[(len(values)*p-1)//100] if values else None
    rtt = sorted(a-c for a,c in zip(acks,called) if a)
    seen = sorted(t for t in received if t)
    delays = sorted(c-s for c,s in zip(called,planned))
    return dict(attempted=len(called),received=len(seen),ack=len(rtt),
                ack8=sum(t<=8000000 for t in rtt),
                plan_ack8=sum(a-s<=8000000 for a,s in zip(acks,planned) if a),
                p50_ns=pct(rtt,50),p95_ns=pct(rtt,95),max_ns=pct(rtt,100),
                late95_ns=pct(delays,95),late_max_ns=delays[-1],
                gap_ns=max((b-a for a,b in zip(seen,seen[1:])),default=None))


def run(sock,role,key):
    me,peer = (b"W",b"M") if role=="win" else (b"M",b"W")
    src = samples(role)
    expected = samples("mac" if role=="win" else "win")
    runs = series()
    count = sum(len(times) for _,_,times in runs)
    called,received,acks = ([0]*count for _ in range(3))
    ready,done = threading.Event(),threading.Event()
    sock.settimeout(0.04)
    errors = []

    def send(kind,i=0,payload=b""):
        try:
            sock.send(encode(key,me,kind,i,payload))
        except (ConnectionRefusedError,ConnectionResetError,BrokenPipeError):
            if ready.is_set():
                raise

    def receive():
        try:
            while not done.is_set():
                try:
                    packet = sock.recv(512)
                except (TimeoutError,socket.timeout):
                    continue
                except (ConnectionRefusedError,ConnectionResetError,BrokenPipeError):
                    if ready.is_set():
                        raise
                    continue
                msg = read(key,peer,packet)
                if msg is None:
                    continue
                kind,i,payload = msg
                if kind==b"H" and not payload:
                    send(b"R")
                elif kind==b"R" and not payload:
                    ready.set()
                elif kind==b"D" and i<count and not received[i] and payload==expected[i%3]:
                    received[i] = CLOCK()
                    send(b"A",i)
                elif kind==b"A" and i<count and called[i] and not acks[i] and not payload:
                    acks[i] = CLOCK()
        except OSError as exc:
            errors.append(type(exc).__name__)
            ready.set()

    worker = threading.Thread(target=receive)
    worker.start()
    try:
        deadline = CLOCK()+150*NS
        while not ready.is_set() and CLOCK()<deadline:
            send(b"H")
            ready.wait(.25)
        if errors or not ready.is_set():
            raise TimeoutError("no handshake")
        start = CLOCK()+NS//2
        chunks = []
        lo = 0
        for k,(hz,policy,times) in enumerate(runs):
            targets = [start+4*k*NS+t for t in times]
            cpu = time.thread_time_ns()
            for i,t in enumerate(targets,lo):
                wait_until(t,policy!="plain")
                called[i] = CLOCK()
                send(b"D",i,src[i%3])
            chunks.append((lo,lo+len(times),hz,policy,targets,time.thread_time_ns()-cpu))
            lo += len(times)
        time.sleep(1)
    finally:
        done.set()
        worker.join()
    if errors:
        raise OSError("receive failed")
    for k,(lo,hi,hz,policy,planned,cpu) in enumerate(chunks):
        result = statistics(planned,called[lo:hi],acks[lo:hi],received[lo:hi])
        if policy.startswith("mute"):
            a,b = received[lo+134:lo+136]
            result["restart_gap_ns"] = b-a if a and b else None
            result["restart_ack_ns"] = acks[lo+135]-planned[135] if acks[lo+135] else None
        print(json.dumps(dict(role=role,segment=k,hz=hz,policy=policy,cpu_ns=cpu,**result)))


def main():
    role, = sys.argv[1:]
    if role not in ("win","mac"):
        raise ValueError("role")
    cfg = json.load(sys.stdin)
    local = endpoint(cfg["ip"],cfg["port"])
    remote = endpoint(cfg["peer"],cfg["remote"])
    key = bytes.fromhex(cfg["trial"])
    if local[0]==remote[0] or len(key)!=32 or cfg["id"]!="oasis-lan-T31b":
        raise ValueError("endpoint or session")
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.IPPROTO_IP,socket.IP_TTL,1)
        sock.bind(local)
        sock.connect(remote)
        run(sock,role,key)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        sys.exit("trial stopped: "+type(exc).__name__)
