"""Mac triggers six fixed checks. All control APIs and test worlds stay on Windows loopback."""
import hmac
import http.client
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import lan_pose as link

TICKS = ((0,0),(3,3),(3,6),(6,None),(6,9),(9,9))


def validate(i,state):
    if state["step"]!=i or (state["a"],state["b"])!=TICKS[i]:
        raise ValueError("unexpected world step")


def serve(sock,key,advance):
    # No peer-controlled command or URL. Only advance the local fixed scenario in order.
    replies = []
    first_lost = None
    limit = time.monotonic()+180
    while time.monotonic()<limit:
        try:
            packet = sock.recv(512)
        except (socket.timeout,TimeoutError,ConnectionResetError,ConnectionRefusedError,BrokenPipeError):
            if not replies:
                try:
                    sock.send(link.encode(key,b"W",b"H"))
                except (ConnectionResetError,ConnectionRefusedError,BrokenPipeError):
                    pass
                time.sleep(.05)
            continue
        req = link.read(key,b"M",packet)
        if req is None:
            continue
        kind,i,payload = req
        if payload or i>len(replies):
            continue
        if kind==b"Z" and i==len(replies)==len(TICKS):
            return
        if kind!=b"Q" or i>=len(TICKS):
            continue
        if i==len(replies):
            state = advance(i)
            validate(i,state)
            if i==2:
                if first_lost is None:
                    first_lost = state
                    continue
                if first_lost!=state:
                    raise ValueError("duplicate advanced physics")
            replies.append(link.encode(key,b"W",b"V",i,json.dumps(state).encode().ljust(412)))
            if len(replies)==len(TICKS):
                limit = time.monotonic()+3
        sock.send(replies[i])
    if len(replies)!=len(TICKS):
        raise TimeoutError("incomplete trial")


def play(sock,key):
    records = []
    limit = time.monotonic()+180
    for i in range(len(TICKS)):
        start = link.CLOCK()
        tries = 0
        while time.monotonic()<limit:
            tries += 1
            try:
                sock.send(link.encode(key,b"M",b"Q",i))
                reply = link.read(key,b"W",sock.recv(512))
            except (socket.timeout,TimeoutError,ConnectionRefusedError,ConnectionResetError,BrokenPipeError):
                if i==0:
                    time.sleep(.05)
                continue
            if reply is None or reply[:2]!=(b"V",i):
                continue
            state = json.loads(reply[2])
            validate(i,state)
            records.append(dict(state,tries=tries,elapsed_ns=link.CLOCK()-start))
            break
        else:
            raise TimeoutError("missing reply")
    sock.send(link.encode(key,b"M",b"Z",len(TICKS)))
    return records


class World:
    def __init__(self,binary,folder):
        self.binary,self.folder = binary,folder
        self.nodes,self.members = {},{}

    def start(self):
        for i in (1,2,3):
            addr = self.members[i]["addr"] if i in self.members else "127.0.0.1:0"
            proc = subprocess.Popen([self.binary,"--id",str(i),"--listen",addr,
                                     "--data",self.folder/str(i)],stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            self.nodes[i] = proc
            ready = json.loads(proc.stdout.readline())
            member = dict(addr=ready["address"],p2p=ready["p2p"],slots=4)
            assert ready["ready"] and ready["id"]==i and self.members.setdefault(i,member)==member

    def stop(self,ids=(1,2,3)):
        for i in ids:
            proc = self.nodes.pop(i,None)
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)
                proc.stdout.close()

    def call(self,i,path,body=None):
        port = int(self.members[i]["addr"].split(":")[1])
        conn = http.client.HTTPConnection("127.0.0.1",port,timeout=4)
        try:
            data = json.dumps(body) if body is not None else None
            conn.request("GET" if data is None else "POST","/"+path,data,{"Content-Type":"application/json"})
            res = conn.getresponse()
            raw = res.read()
            if not 200<=res.status<300:
                raise RuntimeError(path,res.status)
            return json.loads(raw) if raw else None
        finally:
            conn.close()

    def leader(self):
        limit = time.monotonic()+15
        while time.monotonic()<limit:
            for i in self.nodes:
                try:
                    status = self.call(i,"health")
                    if status["state"]=="Leader" and status["leader"]==i:
                        self.call(i,"world")
                        return i
                except (RuntimeError,OSError):
                    pass
            time.sleep(.05)
        raise TimeoutError("no leader")

    def setup(self):
        self.start()
        for i in self.nodes:
            self.call(i,"bootstrap",self.members)
        self.call(1,"init",self.members)
        self.command("configure",workers=list(self.members.items()))
        self.command("create",task="island",bodies=1)

    def command(self,op,**args):
        return self.call(self.leader(),"command",dict(op=op,**args))

    def task(self):
        return self.call(self.leader(),"world")["tasks"]["island"]

    def move(self,seq,x=0,epoch=1):
        return self.command("input",task="island",seq=seq,epoch=epoch,steps=3,impulse=[x,0,0])


def scenario(a,b):
    saved = None
    def advance(i):
        nonlocal saved
        result = dict(step=i)
        if i==1:
            a.move(1,-.1)
            b.move(1,.1)
        if i==2:
            reply = b.move(2)
            result["revision"] = reply["revision"]
            if saved is not None:
                assert saved==reply["view"]
            saved = reply["view"]
        if i==3:
            b.stop((2,3))
            b.call(1,"health")
            try:
                b.call(1,"world")
            except (RuntimeError,OSError):
                b.call(1,"health")
            else:
                raise ValueError("isolated world accepted")
            a.move(2)
            result["target_unavailable"] = True
        if i==4:
            b.stop()
            b.start()
            assert b.task()["view"]==saved
            b.move(3)
            result["resumed"] = True
        if i==5:
            old = a.task()
            target = old["owner"]%3+1
            a.command("migrate",task="island",target=target)
            after = a.task()
            assert after["owner"]==target and after["epoch"]==old["epoch"]+1
            assert after["view"]==old["view"]
            try:
                a.move(3)
            except RuntimeError:
                assert a.task()["view"]==old["view"]
            else:
                raise ValueError("old epoch accepted")
            a.move(3,epoch=after["epoch"])
            result["epoch"] = after["epoch"]
        for name,world in (("a",a),("b",b)):
            if name=="b" and i==3:
                result[name] = None
                continue
            view = world.task()["view"]
            result[name] = view["tick"]
            result[name+"_x"] = view["positions"][0][0]
            if i>0:
                assert result[name+"_x"]*(-1 if name=="a" else 1)>0
        validate(i,result)
        print(json.dumps(result),flush=True)
        return result
    return advance


def main():
    role = sys.argv[1]
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        if role in ("win","mac"):
            cfg = json.load(sys.stdin)
            assert cfg["id"]=="oasis-lan-T31b" and cfg["ip"]!=cfg["peer"]
            key = hmac.digest(bytes.fromhex(cfg["trial"]),b"world-trial","sha256")
            sock.setsockopt(socket.IPPROTO_IP,socket.IP_TTL,1)
            sock.settimeout(.4)
            sock.bind(link.endpoint(cfg["ip"],cfg["port"]))
            sock.connect(link.endpoint(cfg["peer"],cfg["remote"]))
        if role=="mac":
            for row in play(sock,key):
                print(json.dumps(row))
            return
        assert role in ("win","local")
        with tempfile.TemporaryDirectory() as root:
            a,b = [World(sys.argv[2],Path(root)/name) for name in ("a","b")]
            try:
                a.setup()
                b.setup()
                advance = scenario(a,b)
                if role=="win":
                    serve(sock,key,advance)
                else:
                    for i in (0,1,2,2,3,4,5):
                        advance(i)
            finally:
                a.stop()
                b.stop()


if __name__=="__main__":
    main()
