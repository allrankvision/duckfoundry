"""Replay archived sensors through M2 shadow control, without any device transport.

Each arm runs in a fresh process. Only synthetic DISARM frames can reach the
in-memory sink. The reference clock is the Mac monotonic clock, not MCU time.
"""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time

from m2_luwu_host import HOST, RELEASE, ROOT, stage

NS = 10_000_000
TRACE = ROOT / 'runs/m2-goal-p0return-20261220/stock/baseline/trace.json'
DIGEST = 'f8f68e5966814cbd7dd31e99821dbd01be53db35daf8b37d9e8b3e9b6c62b836'
ARMS = {'full': (), 'lite': ('lease',), 'warm': ('warm',), 'both': ('lease', 'warm')}
# Balance time drift and immediate predecessor across blocks.
ORDER = [('full','lite','both','warm'), ('lite','warm','full','both'),
         ('warm','both','lite','full'), ('both','full','warm','lite')]
clock = time.monotonic_ns


def check(valid, message):
    if not valid:
        raise ValueError(message)


def rows(n):
    raw = TRACE.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == DIGEST, 'unexpected archived input')
    source = json.loads(raw)['events']
    check(100 <= n <= len(source), 'invalid window')
    out = source[:n]
    for i, r in enumerate(out):
        check(r['seq'] == out[0]['seq'] + i and r['kind'] == 'feedback'
              and r['imu_ok'] and not r['enabled'] and not r['watchdog']
              and r['mask'] == 32767 and not any(r['servo_errors']), 'invalid sensor history')
    return out


def frame(wire, row, echo, age):
    # Archive includes no raw velocities. No substitute movement or target.
    acc = [round(x * (16384 / 9.8)) for x in row['imu_acc_ms2']]
    gyro = [round(x * 32) for x in row['imu_gyro_dps']]
    return wire.STATE.pack(b'DQS2', 2, 1, row['mask'], row['seq'], row['sample_us'],
                           row['imu_us'], echo, age, 10000, 0, 0, 0, 0,
                           *acc, *gyro, *row['angles'], *([0.] * 30))


class Sink:
    def __init__(self, wire, due):
        self.wire = wire
        self.due = due
        self.calls = []
        self.violations = 0

    def notify(self, method, data):
        sent = clock()
        magic, seq, source, _, mode, *_ = self.wire.COMMAND.unpack(data)
        if (method != 'duck_command' or magic != b'DQC1' or mode != self.wire.DISARM
                or source not in self.due or seq != len(self.calls) + 1):
            self.violations += 1
            raise ValueError('unexpected submission')
        self.calls.append((seq, source, sent))


class Meter:
    """Measure outer acquisition and hold once per role, including nested calls."""
    def __init__(self, lock):
        self.lock = lock
        self.local = threading.local()
        self.records = []

    def __getattr__(self, key):
        return getattr(self.lock, key)

    def __enter__(self):
        started = clock()
        self.lock.acquire()
        state = self.local
        depth = getattr(state, 'depth', 0)
        if not depth:
            state.acquired = clock()
            state.started = started
        state.depth = depth + 1
        return self

    def __exit__(self, *unused):
        state = self.local
        state.depth -= 1
        if not state.depth:
            self.records.append((threading.current_thread().name, state.started,
                                 state.acquired, clock()))
        self.lock.release()


def summary(values):
    x = sorted(values)
    check(x and all(math.isfinite(v) and v >= 0 for v in x), 'invalid series')
    return {'n': len(x), **{name: x[math.ceil(q * len(x))-1] / 1000
                          for name, q in zip(('p50','p99','p999','max'), (.5,.99,.999,1))}}


def measure(folder, arm, n, *, standalone=False, policy_probe=None):
    source = rows(n)
    check(standalone or policy_probe is None, 'probe requires isolated tree')
    sys.setswitchinterval(.001)
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / 'host'
        if standalone:
            from m2_lease_timing import materialize
            pins = materialize(out, arm, instrument=policy_probe is not None)
            sys.path.insert(0, str(out))
        else:
            pins = stage(out, ARMS[arm])
            sys.path[:0] = list(map(str, (out, HOST, RELEASE)))
        import wire, motion_access, posture_controller, controller
        for m in (controller, posture_controller, motion_access, *((wire,) if standalone else ())):
            check(Path(m.__file__).parent == out, 'variant shadowed')
        due = {}
        sink = Sink(wire, due)
        c = posture_controller.PostureController(sink, data_dir=temp)
        check(c.mode == 'shadow', 'not shadow')
        meter = Meter(c.lock)
        c.lock = meter
        lease = motion_access.MotionAccess(c)
        check(lease.lock is c.lock, 'independent lock')
        ticks, warms, rx = [], [], []
        def timed(fn, record):
            def call(*args, **kwargs):
                t = clock()
                result = fn(*args, **kwargs)
                record.append((t, clock()))
                return result
            return call
        lease.tick = timed(lease.tick, ticks)
        c._keep_warm_idle = timed(c._keep_warm_idle, warms)
        policy = threading.Thread(target=c.run, name='policy50', daemon=True)
        if policy_probe is not None:
            policy_probe.worker = policy
            c._m2_probe = policy_probe
        # Prime the filter before starting the normal worker and lease threads.
        start = clock() + 3_000_000
        due.update({r['sample_us']: start + i * NS for i, r in enumerate(source)})
        entered = False
        try:
            for i, row in enumerate(source):
                deadline = due[row['sample_us']]
                left = deadline - clock()
                if left > 0:
                    time.sleep(left / 1e9)
                last = sink.calls[-1] if sink.calls else None
                data = frame(wire, row, last[0] if last else 0,
                             (clock()-last[2])//1000 if last else 0xffffffff)
                before = clock()
                c.receive(data)
                rx.append((row['seq'], deadline, before, clock()))
                if i == 5:
                    policy.start()
                    lease.start()
                    entered = True
            check(policy.is_alive() and lease.thread.is_alive() and lease.speech_thread.is_alive(),
                  'worker died')
        finally:
            c.stop_event.set()
            lease.stop_event.set()
            if entered:
                for thread in (policy, lease.thread, lease.speech_thread):
                    thread.join(1)
                    check(not thread.is_alive(), 'shutdown timeout')
        check(not sink.violations and c.mode == 'shadow' and not c.last_error
              and c.received == n and not c.gaps and not c.bad_frames and c.inferred > 0
              and c.sent == len(sink.calls), f'failed run {c.mode} {c.last_error} {c.received} {c.inferred} {c.sent}')
        cut = start + 50*NS
        end = start + (n-1)*NS
        sends = [(seq, due[stamp], t) for seq, stamp, t in sink.calls]
        streams = dict(receive=rx, submit=sends, tick=ticks, locks=meter.records, warm=warms)
        metrics = summarize(streams, cut, end)
        if standalone:
            from m2_lease_candidate import verify
            verify(out, pins)
        folder.mkdir()
        for name, series in streams.items():
            with (folder/(name+'.csv')).open('x', newline='') as f:
                csv.writer(f).writerows(series)
        result = dict(variant=arm, ticks=n, start=start, end=end, cut=cut, pins=pins,
                      missed_whole_run=c.loop_missed, inferred=c.inferred, disarm=c.sent,
                      hardware_clearance=False, metrics=metrics)
        (folder/'result.json').write_text(json.dumps(result, indent=2))
        print(arm, 'ticks', n, 'missed', c.loop_missed, 'lease P99',
              metrics['tick']['p99'], 'RX wait max', metrics['wait']['max'],
              'warm calls', metrics['warm_count'], flush=True)


def summarize(data, cut, end):
    rx = [(d,a,b) for _,d,a,b in data['receive'] if cut <= d < end]
    sent = [(s,t) for _,s,t in data['submit'] if cut <= t < end]
    intervals = [b[1]-a[1] for a,b in zip(sent,sent[1:])]
    ages = [t-s for s,t in sent]
    lock = [(a,b,c) for role,a,b,c in data['locks'] if role == 'MainThread' and cut <= a < end]
    held = [c-b for role,a,b,c in data['locks'] if role=='voice-motion-lease' and cut<=a<end]
    return dict(callback=summary([b-a for d,a,b in rx]), start_lag=summary([max(0,a-d) for d,a,b in rx]),
                wait=summary([b-a for a,b,c in lock]), held=summary(held),
                tick=summary([b-a for a,b in data['tick'] if cut <= a < end]),
                warm_count=sum(cut <= a < end for a,b in data['warm']),
                interval=summary(intervals), source_to_submit=summary(ages),
                over75=sum(age >= 75000000 for age in ages),
                closer14=sum(gap < 14000000 for gap in intervals))


def suite(out, ticks):
    out.mkdir()
    for block, arms in enumerate(ORDER):
        for name in arms:
            subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), str(out/f'{block}-{name}'),
                            '--arm', name, '--ticks', str(ticks)], check=True, timeout=ticks*.01+20)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--arm', choices=list(ARMS))
    parser.add_argument('--ticks', type=int, default=500)
    opts = parser.parse_args()
    if opts.arm:
        measure(opts.folder, opts.arm, opts.ticks)
    else:
        suite(opts.folder, opts.ticks)
