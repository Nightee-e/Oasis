# /// script
# requires-python = ">=3.10"
# dependencies = ["eclipse-zenoh==1.10.2", "trustme==1.2.1"]
# ///
"""Exercise Zenoh's own recovery on two QUIC routes. Print counts and latency only."""
from contextlib import ExitStack
from datetime import timedelta
import json
from os import urandom
import socket
from time import perf_counter_ns as now, sleep

import trustme
import zenoh
from zenoh import ext

STAGE = "oasis/stage/*"
TICK = 25_000_000
CASES = ("normal", "silent", "closed", "denied")


def measure(case, sent, plain, recovered):
    # The first value seeds Zenoh's per-publisher sequence tracking.
    expected = list(range(9))
    assert plain == (expected if case == "normal" else [0]), (case, plain)
    assert recovered and recovered[0][0] == 0, "no initial delivery"
    times = {}
    for i, received in recovered:
        assert i in expected and received >= sent[i]
        times.setdefault(i, received)
    if case == "denied":
        assert list(times) == [0], "unexpected recovery despite denied replies"
    delay = [times[i] - sent[i] for i in expected[1:] if i in times]
    return dict(case=case, plain=len(plain)-1, received=len(delay),
                timely=sum(dt <= 2*TICK for dt in delay),
                duplicate=len(recovered)-len(times),
                peak_us=(max(delay)+999)//1000 if delay else None,
                span_us=(sent[-1]-sent[0]+999)//1000)


def endpoint():
    with socket.socket(type=socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return f"quic/127.0.0.1:{sock.getsockname()[1]}"


def trial(case):
    ca = trustme.CA()
    cert = ca.issue_cert("127.0.0.1")
    with ExitStack() as stack:
        root = stack.enter_context(ca.cert_pem.tempfile())
        tls = dict(listen_certificate=stack.enter_context(cert.cert_chain_pems[0].tempfile()),
                   listen_private_key=stack.enter_context(cert.private_key_pem.tempfile()))

        def session(role, listen, connect, security, **extra):
            config = dict(mode=role, listen=dict(endpoints=listen), connect=dict(endpoints=connect),
                          transport=dict(link=dict(tls=security)), **extra,
                          scouting=dict(multicast=dict(enabled=False),
                                        gossip=dict(enabled=True, autoconnect=[])))
            return stack.enter_context(zenoh.open(zenoh.Config.from_json5(json.dumps(config))))

        def router(address, deny, **extra):
            regions = [dict(filters=[dict(region_names=[n])]) for n in ("left", "right")]
            rule = dict(id="block", messages=deny, flows=["egress"],
                        permission="deny", key_exprs=[STAGE])
            acl = dict(enabled=True, default_permission="allow", rules=[rule],
                       subjects=[dict(id="any")], policies=[dict(rules=["block"], subjects=["any"])])
            return session("router", [address], [], tls, gateway=dict(south=regions),
                           access_control=acl, **extra)

        # Only A may forward pushes. Only B may forward cache replies.
        a = endpoint()
        limit = dict(flows=["egress"], messages=["put"], rules=[dict(key_expr=STAGE, freq=1)])
        primary = router(a, ["reply"], downsampling=[limit] if case in ("silent", "denied") else [])
        b = endpoint()
        backup = router(b, ["put", "reply"] if case == "denied" else ["put"])
        peers = [session("peer", [], [a, b], dict(root_ca_certificate=root), region_name=n)
                 for n in ("left", "right")]
        pubs, subs, sent = [], [], [[], []]
        packets = [[bytes([d, i])+urandom(158) for i in range(9)] for d in (0, 1)]
        plain, recovered = [[], []], [[], []]
        for d in (0, 1):
            key = f"oasis/stage/{d}"
            pubs.append(ext.declare_advanced_publisher(
                peers[d], key, cache=ext.CacheConfig(max_samples=1),
                sample_miss_detection=ext.MissDetectionConfig()))
            subs.append(peers[1-d].declare_subscriber(
                key, lambda s, d=d: plain[d].append(s.payload.to_bytes())))
            subs.append(ext.declare_advanced_subscriber(
                peers[1-d], key, lambda s, d=d: recovered[d].append((s.payload.to_bytes(), now())),
                recovery=ext.RecoveryConfig(periodic_queries=timedelta(milliseconds=10))))

        sleep(.2)
        assert all(len(list(n.info.links())) == 2 for n in [primary, backup, *peers])
        start = now()
        for i in range(9):
            sleep(max(0, start+i*TICK-now())/1e9)
            for d in (0, 1):
                sent[d].append(now())
                pubs[d].put(packets[d][i])
            if i == 0 and case == "closed":
                sleep(.010)
                primary.close()
        sleep(.15)
        if case == "closed":
            assert all(len(list(n.info.links())) == 1 for n in peers)
        assert len(list(backup.info.links())) == 2
    # Match all 160 bytes after the sessions stop. A wrong payload fails the run.
    rows = []
    for d in (0, 1):
        identify = packets[d].index
        counts = measure(case, sent[d], [identify(p) for p in plain[d]],
                         [(identify(p), t) for p, t in recovered[d]])
        rows.append(dict(direction=d, **counts))
    return rows


if __name__ == "__main__":
    passed = True
    for case in (*CASES, *reversed(CASES)):
        for row in trial(case):
            print(json.dumps(row), flush=True)
            passed &= row["duplicate"] == 0 and row["timely"] == (0 if case == "denied" else 8)
    raise SystemExit(0 if passed else 1)
