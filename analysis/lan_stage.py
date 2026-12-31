"""Two agreed hosts, two logical stage schedules, and expiring pose grants."""
import csv
import hmac
import json
from pathlib import Path
import socket
import sys
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import lan_pose as link

NS = link.NS
MS = NS//1000


def cases(turn):
    order = [("T",0),("D",0),("D",1),("T",1),("D",2),("T",2),("T",3),("D",3)]
    plans = [(m,f,34+(f+turn-1)%2) for m,f in order]
    return plans if turn==1 else plans[::-1]


def stages(mode,fault):
    if mode=="T":
        jobs = [(20*j,4*j//5,j%2) for j in range(250)]
    else:
        jobs = [(25*g,g,lane) for g in range(200) for lane in (0,1)]
    return [(t,g,lane) for t,g,lane in jobs if not (2000<=t<3000 and fault&(1<<lane))]


def poses(floor):
    with (link.HERE/"lan-paired.csv").open(encoding="ascii") as f:
        return [(int(r["start_ns"]),r["layer"]=="base")
                for r in csv.DictReader(f) if int(r["protected"])==floor]


def notice(epoch,floor):
    # Re-send an earlier notice or intentionally give the wrong table ID.
    return [(epoch,floor),None,(epoch-2,floor),(epoch,69-floor),(epoch,floor)][epoch%5]


def longest_missing(seen,count):
    points = [-1,*sorted(seen),count]
    return max(b-a-1 for a,b in zip(points,points[1:]))


def plan(turn):
    jobs = []
    for k,(mode,fault,floor) in enumerate(cases(turn)):
        for t,g,lane in stages(mode,fault):
            jobs.append(((5000*k+t)*MS,"stage",g,lane))
        for epoch in range(5*k,5*k+5):
            msg = notice(epoch,floor)
            if msg:
                jobs.append((epoch*NS-600*MS,"grant",msg[0],msg[1]))
            for t,base in poses(floor):
                jobs.append((epoch*NS+t,"base" if base else "bonus",epoch,floor))
    return sorted(jobs)


def payload(job,i,frames):
    _,kind,g,lane = job
    if kind=="stage":
        return bytes([g,lane])*80
    return frames[i%3]


def summary(jobs,turn,start,called,acks,received,grants):
    for k,(mode,fault,floor) in enumerate(cases(turn)):
        begin = 5*k*NS
        stage = [i for i,(t,kind,_,_) in enumerate(jobs)
                 if kind=="stage" and begin<=t<begin+5*NS]
        # A cycle-89 sample can be scheduled just after the next second.
        pose = [i for i,(_,kind,epoch,_) in enumerate(jobs)
                if kind in ("bonus","base") and epoch//5==k]
        seen = {}
        newest = -1
        displayed = []
        for i in sorted((i for i in stage if received[i]),key=received.__getitem__):
            g = jobs[i][2]
            seen.setdefault(g,received[i])
            if g>newest:
                newest = g
                displayed.append(received[i])
        timely = {jobs[i][2] for i in stage if acks[i] and
                  acks[i]<=start+begin+(jobs[i][2]*25+50)*MS}
        poses_sent = [sum(bool(called[i]) for i in pose if jobs[i][2]==epoch)
                      for epoch in range(k*5,k*5+5)]
        assert all(n==floor for n in poses_sent[1:4])
        yield dict(turn=turn,segment=k,mode=mode,fault=fault,floor=floor,
                   sent=len(stage),ack=sum(bool(acks[i]) for i in stage),
                   received=sum(bool(received[i]) for i in stage),unique=len(seen),
                   shown=len(displayed),miss_run=longest_missing(seen,200),
                   gap_ns=max((b-a for a,b in zip(displayed,displayed[1:])),default=None),
                   ack50=len(timely),miss50_run=longest_missing(timely,200),
                   pose_sent=poses_sent,pose_received=sum(bool(received[i]) for i in pose),
                   pose_ack=sum(bool(acks[i]) for i in pose),
                   pose_ack8=sum(bool(acks[i]) and acks[i]<=start+jobs[i][0]+8*MS for i in pose),
                   unauthorized=sum(bool(received[i]) and jobs[i][1]=="bonus"
                                    and jobs[i][2]%5 in (1,2,3) for i in pose),
                   grant_packets=sum(len(arrivals) for (epoch,_),arrivals in grants.items()
                                     if k*5<=epoch<k*5+5))


def run(sock,role,key,turn):
    me,peer = (b"W",b"M") if role=="win" else (b"M",b"W")
    frames = link.samples(role)
    expected = link.samples("mac" if role=="win" else "win")
    jobs = plan(turn)
    called,acks,received = ([0]*len(jobs) for _ in range(3))
    grants = {}
    ready,done = threading.Event(),threading.Event()
    sock.settimeout(.04)
    errors = []

    def send(kind,i=0,data=b""):
        try:
            sock.send(link.encode(key,me,kind,i,data))
        except (ConnectionRefusedError,ConnectionResetError,BrokenPipeError):
            if ready.is_set():
                raise

    def receive():
        while not done.is_set():
            try:
                packet = sock.recv(512)
            except (socket.timeout,TimeoutError):
                continue
            except (ConnectionRefusedError,ConnectionResetError,BrokenPipeError):
                if ready.is_set():
                    raise
                continue
            msg = link.read(key,peer,packet,(36,196,448))
            if not msg:
                continue
            kind,i,data = msg
            if kind==b"H" and not data:
                send(b"R")
            elif kind==b"R" and not data:
                ready.set()
            elif kind==b"G" and not data:
                grants.setdefault(divmod(i,100),[]).append(link.CLOCK())
            elif i<len(jobs) and kind==b"D" and not received[i] and jobs[i][1]!="grant":
                if data==payload(jobs[i],i,expected):
                    received[i] = link.CLOCK()
                    send(b"A",i)
            elif i<len(jobs) and kind==b"A" and not data and called[i] and not acks[i]:
                acks[i] = link.CLOCK()

    def listen():
        try:
            receive()
        except Exception as exc:
            errors.append(type(exc).__name__)
            ready.set()

    worker = threading.Thread(target=listen)
    worker.start()
    try:
        limit = link.CLOCK()+150*NS
        while not ready.is_set() and link.CLOCK()<limit:
            send(b"H")
            ready.wait(.2)
        if not ready.is_set() or errors:
            raise TimeoutError("no peer")
        start = link.CLOCK()+NS
        for i,(t,kind,epoch,floor) in enumerate(jobs):
            link.wait_until(start+t,True)
            if errors:
                raise OSError("receiver ended")
            if kind=="grant":
                send(b"G",epoch*100+floor)
                continue
            if kind=="bonus" and grants.get((epoch,floor),[start+41*NS])[0]>start+epoch*NS:
                continue
            called[i] = link.CLOCK()
            send(b"D",i,payload(jobs[i],i,frames))
        time.sleep(1)
    finally:
        done.set()
        worker.join()
    if errors:
        raise OSError("receive failed")
    return list(summary(jobs,turn,start,called,acks,received,grants))


def main():
    role,num = sys.argv[1:]
    if role not in ("win","mac") or num not in ("1","2") or time.time()+200>=1798690710:
        raise ValueError("scope")
    cfg = json.load(sys.stdin)
    trial = bytes.fromhex(cfg["trial"])
    if cfg["id"]!="oasis-lan-T31b" or cfg["ip"]==cfg["peer"] or len(trial)!=32:
        raise ValueError("session")
    key = hmac.digest(trial,("stage-trial-"+num).encode(),"sha256")
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.IPPROTO_IP,socket.IP_TTL,1)
        sock.bind(link.endpoint(cfg["ip"],cfg["port"]))
        sock.connect(link.endpoint(cfg["peer"],cfg["remote"]))
        for row in run(sock,role,key,int(num)):
            print(json.dumps(dict(role=role,**row)))


if __name__=="__main__":
    main()
