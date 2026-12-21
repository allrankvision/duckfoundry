"""Isolate host ONNX preparation in memory. No transport, servo or board trajectory."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from m2_luwu_concurrent import HOST, RELEASE, check, stage, summary


class NoTransport:
    def __getattr__(self, name):
        raise AssertionError('unexpected transport access: ' + name)


def guards(c):
    # Only exercise the preparation state machine, never an outer motion API.
    model = c.sitstand_policy
    for case in ('no_pass', 'invalid', 'cancel', 'busy', 'mcu'):
        c._queue_action_locked('stand', model, 1.)
        if case == 'invalid':
            c._keep_warm_idle()
            check(c.action_preparation['warm_passes'] == 1, case)
        elif case == 'cancel':
            c._cancel_preparation_locked()
        elif case == 'busy':
            # Simulate a busy worker even when the real lock is reentrant.
            import threading
            lock = c.policy_lock
            c.policy_lock = threading.Lock()
            with c.policy_lock:
                c._keep_warm_idle()
            c.policy_lock = lock
        elif case == 'mcu':
            c.mode = 'posture_v1'
            c._keep_warm_idle()
            c.mode = 'shadow'
        if case in ('busy','mcu'):
            check(c.action_preparation['warm_passes'] == 0, case)
        c._advance_preparation_locked(1.25, case != 'invalid')
        check(c.sitstand_phase == 'idle', case)
        c._advance_preparation_locked(1.50, True)
        check(c.sitstand_phase == 'idle' and not c.action_preparation, case)
        check(('timed out' in c.last_error) == (case != 'cancel'), case)
    c.last_error = ''


def bench(arm):
    with tempfile.TemporaryDirectory() as root:
        folder = Path(root)/'source'
        pins = stage(folder, ('warm',) if arm == 'warm' else ())
        sys.path[:0] = list(map(str, (folder, HOST, RELEASE)))
        import controller, posture_controller
        check(Path(controller.__file__).parent == folder, 'source')
        c = posture_controller.PostureController(NoTransport(), data_dir=root)
        model = c.sitstand_policy
        check(c.mode == 'shadow' and model.loaded, 'initial')
        for name in ('policy.py', 'xgoduck_sitstand.onnx'):
            pins[name] = hashlib.sha256((RELEASE/name).read_bytes()).hexdigest()
        results = []
        count = idle = 0
        warm = c._keep_warm_idle
        def counted():
            nonlocal idle
            if c.action_preparation is None:
                idle += 1
            warm()
        c._keep_warm_idle = counted

        def step():
            nonlocal count, idle
            count += 1
            check(count < 400 and c.mode == 'shadow', 'loop')
            now = time.monotonic()
            if c.action_preparation is None:
                if count < 21:
                    return
                model.reset_action_filter()
                c.sitstand_phase = 'sit'
                c._queue_action_locked('stand', model, now)
            pending = c.action_preparation
            c._advance_preparation_locked(now, True)
            if c.action_preparation is not None:
                return
            check(c.sitstand_phase == 'stand' and pending['warm_passes'] > 0, 'premature')
            elapsed = now - pending['requested_at']
            check(.2 <= elapsed < .5, 'preparation')
            t = time.monotonic_ns()
            action = model.infer([0.,0.,-1.], [0.]*3, model.default_deg, [0.]*15,
                                 [0.]*3, [0.]*4, action_alphas=controller.SITSTAND_STAND_ALPHAS)
            target = model.action_to_deg(action, action_scale=controller.SITSTAND_STAND_ACTION_SCALE)
            end = time.monotonic_ns()
            check(len(target) == 15 and all(map(math.isfinite,target)), 'target')
            results.append(dict(idle=idle, passes=pending['warm_passes'],
                                wait_ns=round(elapsed*1e9), first_ns=end-t,
                                target=list(map(float,target))))
            c._cancel_actions_locked()
            idle = count = 0
            if len(results) == 8:
                c.stop_event.set()

        c.step = step
        c.run()
        check(len(results) == 8 and not c.last_error and not c.sent, 'loop failed '+c.last_error)
        with c.lock:
            guards(c)
        return dict(arm=arm, pins=pins, results=results, missed=c.loop_missed, hardware_clearance=False)


def review(blocks):
    ref = blocks[0]['results'][0]['target']
    out = {}
    for arm in ('full', 'warm'):
        subset = [b for b in blocks if b['arm'] == arm]
        records = [r for b in subset for r in b['results']]
        check(len(records)==16 and all(r['target']==ref for r in records), 'output mismatch')
        out[arm] = dict(wait_us=summary([r['wait_ns'] for r in records]),
                        first_us=summary([r['first_ns'] for r in records]),
                        idle=sum(r['idle'] for r in records),
                        passes=sum(r['passes'] for r in records),
                        missed=sum(b['missed'] for b in subset))
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--arm', choices=['full','warm'])
    args = parser.parse_args()
    if args.arm:
        print(json.dumps(bench(args.arm)))
    else:
        blocks = [json.loads(subprocess.check_output(
            [sys.executable, '-B', __file__, '--arm', arm], timeout=15))
            for arm in ('full','warm','warm','full')]
        print(json.dumps(dict(blocks=blocks, summary=review(blocks)), indent=2))
