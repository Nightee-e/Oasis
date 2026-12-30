"""Driver checks for buffered_udp.py. No sockets or wall clock needed."""
from pathlib import Path
import random
import runpy
import unittest

api = runpy.run_path(str(Path(__file__).with_name("buffered_udp.py")))
P, D, N, WARM = (api[k] for k in ("P", "D", "N", "WARM"))


class ConsumerTests(unittest.TestCase):
    def test_order_and_peak(self):
        trials = list(api["trials"]())
        self.assertEqual(len(trials), 20)
        self.assertEqual(trials[:10], [(0, c, r) for c in api["udp"]["CASES"] for r in (45, 50)])
        self.assertEqual([(1, c, r) for _, c, r in trials[:10]], trials[:9:-1])
        for first, _, rate in trials:
            sizes = [len(api["routes"](i, rate, first)) for i in range(N)]
            self.assertEqual((sum(sizes), min(sizes), max(sizes)), (2*rate, 1, 2))

    def test_inclusive_deadline(self):
        app = api["Consumer"](50)
        self.assertEqual(app.poll(D, 0, lambda: D), D+1)
        app.receive(0, D, b"ok")
        app.receive(0, D, b"duplicate")
        self.assertEqual(app.poll(D, 0, lambda: D), D+20_000_000)
        app.poll(D+20_000_000, 0, lambda: D+20_000_000)
        self.assertEqual(app.state, b"ok")
        app.receive(1, D+P+1, b"late")
        app.poll(4*P, 0, lambda: 4*P)
        self.assertEqual(app.state, b"ok")

    def test_late_wake_does_not_shift_schedule(self):
        app = api["Consumer"](45)
        for g in (1, 0, 2, 4):
            app.receive(g, max(g*P, P), bytes([g]))
        app.poll(5*P, 0, lambda: 5*P)
        self.assertEqual(app.batches, [[5*P, [0, 1, 2]]])
        self.assertEqual(app.state, b"\2")
        self.assertEqual(app.poll(6*P, 0, lambda: 6*P), 166_666_667)

    def test_random_arrivals_versus_offline(self):
        rng = random.Random(825)
        for rate, plan in api["plans"].items():
            for _ in range(30):
                app = api["Consumer"](rate)
                reads = {i: i*P+rng.randrange(D+P) for i in range(N)}
                ids = [i for i, t in reads.items() if t <= i*P+D]
                times, breaks = plan.schedule(ids)
                targets = dict(zip(ids, plan.rounded(times)))
                events = sorted((t, i) for i, t in reads.items())
                wake = 0
                while events or wake is not None:
                    t = min([v for v in (events[0][0] if events else None, wake) if v is not None])
                    while events and events[0][0] == t:
                        _, i = events.pop(0)
                        app.receive(i, t, bytes([i]))
                    wake = app.poll(t, 13, lambda: t+13)
                    self.assertTrue(wake is None or wake > t)
                self.assertEqual(api["release"]["flatten"](app.batches, targets), targets)
                self.assertEqual(app.breaks, breaks)

    def test_full_synthetic_replay_and_validation(self):
        for rate, plan in api["plans"].items():
            gen = [0]*(N+WARM)
            hops, rank = [], 0
            for i in range(-WARM, N):
                row = [None, None]
                for lane in api["routes"](i, rate, 0):
                    row[lane] = [1, 2, 3, [[4, rank]]]
                    rank += 1
                hops.append(row)
            times, breaks = plan.schedule(list(range(N)))
            batches = [[t, [i]] for i, t in enumerate(plan.rounded(times))]
            record = dict(first=0, case="clear", rate=rate, generated=gen, hops=hops,
                          batches=batches, breaks=breaks)
            result = api["analyze"](record)
            self.assertEqual(result["over_four_frames"], [])
            self.assertEqual(result["source"], 2*rate)
            self.assertEqual(result["memory"]["max_lag_ns"], 0)
            self.assertRaises(ValueError, api["analyze"], dict(record, breaks=[0]))
            self.assertRaises(ValueError, api["analyze"], dict(record, rate=95-rate))
            batches[0][0] -= 1
            self.assertRaises(ValueError, api["analyze"], record)


if __name__ == "__main__":
    unittest.main()
