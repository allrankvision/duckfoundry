"""Replay publication vs dispatch under a real RLock using controlled virtual time.

Only historical feedback and the DISARM paths in the hash-pinned host methods
are used. No robot driver, live application, credentials or network are loaded.
"""

import argparse
import hashlib
import json
import struct
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace as NS

import m2_host_timing as host

RUNS = Path(__file__).resolve().parents[1] / "runs"
RX_DIGEST = "18dc9b448c885bda5951e25400e48e7d795c5ddb00a99087229980f765946749"
TX_DIGEST = "1a58a9b98a55314d7ab990d3cb9452840701604a8cef67b9eb78e95e9db2586f"
ARCHIVE = RUNS / "m2-controller-20261219-p0-rt/probe01"
if not __debug__:
    raise RuntimeError("run with assertions")


def inputs():
    raw = (ARCHIVE / "tape0.bin").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == RX_DIGEST
    frames = {
        r[0]: r for r in struct.iter_unpack("<16I2Q", raw) if 91844 <= r[0] <= 91851
    }
    raw = (ARCHIVE / "tape1.bin").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == TX_DIGEST
    tx = {r[0]: r for r in struct.iter_unpack("<5I2Q", raw) if 45631 <= r[0] <= 45634}
    assert [r[1] for r in tx.values()] == [91844, 91846, 91848, 91850]
    assert not any(r[3] for r in tx.values())
    return frames, tx


class Time(threading.local):
    now = delay = work = tail = duration = 0
    receiving = False

    def monotonic(self):
        # RX stamps the decoded frame before it attempts to lock. The sender
        # calls monotonic after notify; it must not pay the injected RX delay.
        value = self.now / 1e9
        if self.receiving:
            self.now += self.delay
        return value

    def monotonic_ns(self):
        return self.now


class OrderedLock:
    """Make the loser actually try a held lock before the winner continues."""

    def __init__(self, clock):
        self.base = threading.RLock()
        self.clock = clock
        self.receiver_first = None
        self.held, self.waiting = threading.Event(), threading.Event()
        self.free = 0

    def _is_owned(self):
        return self.base._is_owned()

    def __enter__(self):
        if self.receiver_first is None:
            self.base.acquire()
        elif self.clock.receiving == self.receiver_first:
            self.base.acquire()
            self.held.set()
            if not self.waiting.wait(3):
                self.base.release()
                raise RuntimeError("missing contender")
        else:
            assert self.held.wait(3)
            assert not self.base.acquire(blocking=False)
            self.waiting.set()
            assert self.base.acquire(timeout=3)
        self.clock.now = max(self.clock.now, self.free)

    def __exit__(self, *exc):
        self.free = self.clock.now
        self.base.release()


class Fixture:
    def __init__(self, root, version, traced, capacity=64):
        clock = self.time = Time()
        self.lock = OrderedLock(clock)
        self.trace = (
            host.Trace(self.lock, capacity, clock.monotonic_ns) if traced else None
        )
        self.sent = []

        def notify(name, packet):
            assert name == "duck_command" and packet[2] == 0 and self.lock._is_owned()
            self.sent.append(packet)
            clock.now += clock.duration

        def update(*a, **kw):
            clock.now += clock.work
            return {"imu_fusion_updated": False, "imu_fusion_ready": False}

        def glide(_):
            clock.now += clock.tail

        env = {
            "time": clock,
            "threading": threading,
            "decode_state": lambda x: x,
            "encode_command": lambda *x: x,
            "elapsed_us": lambda a, b: (a - b) & host.MASK,
            "FEEDBACK_HOLD_S": 0.15,
        }
        receiver, timer = host.load_methods(root / "host", version, env, self.trace)
        c = self.c = receiver()
        c.__dict__.update(
            lock=self.lock,
            feedback=None,
            mode="shadow",
            arm_pending=False,
            stop_event=threading.Event(),
            twist=(0, 0, 0),
            filter=NS(update=update, correct_imu=lambda a, b: (a, b)),
            _imu_record=None,
            _imu_source_us=None,
            _servo_feedback_history=[],
            stall=NS(phase="idle", last_sample=None),
            servo_feedback_log=None,
            trace_events=[],
            trace_epoch=1,
            received=0,
            rx_times=[],
            rx_intervals=[],
            _check_roller_glide_locked=glide,
            gaps=0,
            feedback_gaps=[],
            bad_frames=0,
            loop_missed=0,
            seq=45631,
            sent=0,
            bridge=NS(notify=notify),
            _command_tx_at=None,
            rx_time=0.0,
        )
        self.timer = c._m2_idle_clock = timer(c)

    def receive(self, seq, sample, rx, work, delay=0, tail=0):
        t = self.time
        t.receiving, t.now, t.delay, t.work, t.tail = True, rx, delay, work, tail
        frame = NS(
            seq=seq,
            sample_us=sample,
            imu_us=sample,
            command_seq=0,
            enabled=False,
            report_drops=0,
            overruns=0,
            acc=(),
            gyro=(),
            angles=(),
            velocities=(),
            imu_ok=True,
            mask=32767,
            servo_errors=None,
            targets=(seq,),
            knee_load_raw=0,
            posture_status=0,
            flags=0,
        )
        self.c.receive(frame)
        t.receiving = False

    def dispatch(self, requested, duration=0):
        self.time.receiving = False
        self.time.now, self.time.duration = requested, duration
        return self.timer.dispatch(requested)

    def race(self, receiver_first, receive, dispatch):
        self.lock.receiver_first = receiver_first
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                a, b = pool.submit(receive), pool.submit(dispatch)
                a.result(timeout=5)
                assert b.result(timeout=5) == 0
                assert self.lock.waiting.is_set()
        finally:
            self.lock.receiver_first = None

    def result(self):
        return {
            "sent": self.sent,
            "feedback": [(r["seq"], r["ns"]) for r in self.c.trace_events],
            "latest": self.c.feedback.seq,
            "gate": self.timer.next_ns,
            "skipped": self.timer.skipped,
            "wait": self.timer.max_wait,
            "age": self.timer.max_age,
            "notify": self.timer.max_notify,
        }


def scenario(frames, tx, rx_first, traced, output):
    f = Fixture(ARCHIVE, "rt01", traced)
    origin = frames[91847][17]

    def receive(i, delay=0, tail=0):
        row = frames[i]
        f.receive(
            i, row[1], row[16] - origin + 1_000_000_000, row[17] - row[16], delay, tail
        )

    def duration(i):
        return tx[i][6] - tx[i][5]

    # Translate the Linux time origin without changing any RX intervals.
    zero = 1_000_000_000
    receive(91845)
    f.timer.slot = f.timer.last = 91844 // 2
    f.timer.last_begin = zero + tx[45631][5] - origin
    f.timer.next_ns = f.timer.last_begin + 14_000_000
    assert f.dispatch(zero + tx[45632][5] - origin) == 0 and not f.sent
    receive(91847)
    assert f.dispatch(zero + 1_000_000, duration(45632)) == 0
    receive(91848)
    assert f.dispatch(zero + tx[45633][5] - origin) == 9_181_196
    # Decode time and decision request stay fixed. In the TX-first scenario
    # the new RX callback is delayed before trying to lock. The old RX-to-log
    # interval is assigned entirely to work under lock (a hypothesis).
    f.race(
        rx_first,
        lambda: receive(91849, 0 if rx_first else 309_717, 50_000),
        lambda: f.dispatch(zero + 15_000_000, duration(45633)),
    )
    assert f.c.feedback.seq == 91849
    assert f.dispatch(f.lock.free) == 0 and len(f.sent) == 2
    receive(91850)
    assert f.dispatch(zero + tx[45634][5] - origin) > 0
    assert f.dispatch(f.timer.next_ns, duration(45634)) == 0
    result = f.result()
    assert [p[3][0] for p in f.sent] == [91847, 91849 if rx_first else 91848, 91850]
    assert not f.timer.skipped
    if traced:
        data = f.trace.seal()
        rows = host.decode(data)
        path = output / ("rx-first.bin" if rx_first else "tx-first.bin")
        receipt = f.trace.export(path)
        assert receipt["rows"] == len(rows) and path.read_bytes() == data
        (second,) = [e for e in rows if e.command == 45633]
        (callback,) = [e for e in rows if e.kind == host.RX and e.source == 91849]
        assert (callback.ordinal < second.ordinal) == rx_first
        assert second.source == result["sent"][1][3][0]
        assert second.requested == zero + 15_000_000
        assert callback.rx_ns == zero + 14_740_283
        assert second.point - zero == (15_123_385 if rx_first else 15_000_000)
        assert callback.point - zero == (15_073_385 if rx_first else 15_535_881)
        assert [e.outcome for e in rows if e.kind == host.TX] == [
            host.REJECTED,
            host.SENT,
            host.DEFERRED,
            host.SENT,
            host.REJECTED,
            host.DEFERRED,
            host.SENT,
        ]
    return result


def worker_check():
    """Real Event wake-up in both snapshots. No timer threads left running."""
    for version, root in (
        ("rt01", ARCHIVE),
        ("rt02", RUNS / "m2-controller-20261219-p0-rt02/probe01"),
    ):
        for age in (74999999, 75000000):
            f = Fixture(root, version, True)
            ready = threading.Event()
            done = threading.Event()
            original = f.timer.dispatch

            def once(requested, fixture=f, dispatch=original, end=done):
                try:
                    return dispatch(requested)
                finally:
                    fixture.c.stop_event.set()
                    end.set()

            f.timer.dispatch = once

            def worker(fixture=f, delta=age, start=ready):
                fixture.time.now = 1_000_000_000 + delta
                start.set()
                fixture.timer.worker()

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            try:
                assert ready.wait(2)
                f.receive(3000, 36000000, 1_000_000_000, 10000)
                assert done.wait(2) and f.timer.error is None
            finally:
                f.c.stop_event.set()
                f.timer.event.set()
                thread.join(2)
            assert not thread.is_alive()
            rows = host.decode(f.trace.seal())
            assert len(rows) == 2 and len(f.sent) == int(age < 75000000)
            assert rows[-1].outcome == (host.SENT if age < 75000000 else host.REJECTED)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=False)
    worker_check()
    frames, tx = inputs()
    report = {}
    for first in (False, True):
        result = scenario(frames, tx, first, False, out)
        assert result == scenario(frames, tx, first, True, out)
        report["rx_first" if first else "tx_first"] = result
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
