"""Stage isolated M2 host A/B variants. No main import, Bridge or device installation.

Adapted to the archived M2 host from LuwuDynamics/xgoduck_runtime_arduino
6186a14, python/{controller,motion_access,motion_calibration,main}.py.
"""
from hashlib import sha256
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / 'runs/m2-controller-20261218-link-charged/base/python'
RELEASE = ROOT / 'runs/m2-desk-hold-xHuQPxcR/release/python'
PINS = {
    'controller.py': (HOST, 'd412940009de981a543f94773f2d39b338ea5a78224ee0a1179361ed0e7fc6a2'),
    'posture_controller.py': (HOST, 'fa198e192283c56cc1faad82442f8bdb2e252b0a159cce843358729fee62aeba'),
    'motion_access.py': (RELEASE, 'bb2759ab72d67023386da9135a0d85e7acfe647356a56def79bc67905f932a79'),
    'motion_calibration.py': (RELEASE, '7504e04caf0f9028449d04d2b103e6e4ec0a8faca63cd053468e0f6317091ba3'),
}
VARIANTS = frozenset(('lease', 'warm', 'affinity'))


def lease_snapshot(c):
    """Internal tick and speech consumers only. Respect custom status providers."""
    from posture_controller import PostureController
    if type(c) is not PostureController or 'status' in vars(c):
        return c.status()
    from controller import MOTOR_IDS, SERVO_FEEDBACK_GRACE_FRAMES, SERVO_FEEDBACK_GRACE_US
    from motion_calibration import IMU_LOAD_ERROR
    from wire import ALL_MASK, elapsed_us

    with c.lock:
        now = time.monotonic()
        f = c.feedback
        age = now - c.rx_time if f else None
        preparation = c.action_preparation
        recovery = c.recovery.status()
        recovery['active'] = c.mode in ('shadow', 'policy')
        # The release shortcut loses M2's retreat override and uses nonzero
        # (even elapsed) kick deadlines. Preserve the full M2 decisions.
        if c.stall.phase == 'retreat':
            recovery['phase'] = 'retreat'
        result = dict(
            mode=c.mode, last_error=IMU_LOAD_ERROR if c._imu_load_failed else c.last_error,
            fault_hold=c.fault_hold and c.mode in ('policy', 'hold'),
            bridge_recovery=c.bridge_recovery, recovery=recovery,
            arming=c._arm_deadline is not None and not (f and f.enabled),
            feedback_age_ms=age * 1000 if f else None,
            full_robot_ready=bool(f and f.imu_ok and f.mask == ALL_MASK and age < .15),
            action_preparation=dict(active=bool(preparation),
                                    action=preparation['name'] if preparation else None),
            pick={'active': c.pick_active}, roulade={'active': c._roulade_on(now)},
            sitstand=dict(active=c.sitstand_phase != 'idle', phase=c.sitstand_phase),
        )
        for side in ('left', 'right'):
            result[side + '_kick'] = {'active': c.kick_side == side and c.kick_until > now}
        if f:
            covered = f.mask
            if covered != ALL_MASK:
                for seq, stamp, received, mask in c._servo_feedback_history:
                    if (elapsed_us(f.seq, seq) <= SERVO_FEEDBACK_GRACE_FRAMES
                            and elapsed_us(f.sample_us, stamp) <= SERVO_FEEDBACK_GRACE_US
                            and now <= received + SERVO_FEEDBACK_GRACE_US / 1e6):
                        covered |= mask
            result.update(imu_ok=f.imu_ok, enabled=f.enabled,
                          mcu_watchdog=bool(f.flags & 4), mcu_command_age_us=f.command_age_us,
                          gravity=c.filtered['grav'] if c.filtered else None,
                          servo_ids=[i for j, i in enumerate(MOTOR_IDS) if f.mask & (1 << j)],
                          motion_servo_ids=[i for j, i in enumerate(MOTOR_IDS) if covered & (1 << j)],
                          missing_joint_ids=[i for j, i in enumerate(MOTOR_IDS) if not f.mask & (1 << j)])
        if c._needs_centering and not result['last_error']:
            result['last_error'] = c._center_message()
        avoidance = c.forward_avoidance
    # Match AppController lock nesting. The tick caller may hold the outer RLock.
    if avoidance is not None:
        result['obstacle_avoidance'] = avoidance.status()
        with c.lock:
            result['obstacle_avoidance']['awaiting_new_command_sources'] = sorted(c._forward_release)
    return result


def warm_due(tick, preparing, slack):
    return slack > .008 if preparing else tick % 10 == 0 and slack > .012


def partition(os_api):
    """Bind the lease workers to the second CPU in the affinity experiment.

    Avoid pinning main before it creates the policy thread. On M2 that can
    hide the original CPU set. Keep policy50 on the first CPU in this variant.
    """
    try:
        available = sorted(os_api.sched_getaffinity(0))
        if len(available) < 4:
            return None
        cpu = available[1]
        os_api.sched_setaffinity(0, {cpu})
        return cpu if os_api.sched_getaffinity(0) == {cpu} else None
    except (OSError, AttributeError):
        return None


def replace_once(src, before, after):
    if src.count(before) != 1:
        raise ValueError('unexpected source: ' + before)
    return src.replace(before, after)


def stage(out, features):
    """Build only in a new offline directory. Leave all defaults untouched."""
    if not set(features) <= VARIANTS:
        raise ValueError(features)
    sources = {}
    for name, (folder, digest) in PINS.items():
        raw = (folder / name).read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError('archive mismatch: ' + name)
        sources[name] = raw.decode()
    access = sources['motion_access.py']
    if 'lease' in features:
        for target, end in [('tick_speech', '@staticmethod'), ('tick', 'def start(')]:
            start = access.index('    def ' + target + '(')
            stop = access.index('    ' + end, start)
            body = replace_once(access[start:stop], 'self.controller.status()',
                                'lease_snapshot(self.controller)')
            access = access[:start] + body + access[stop:]
        access += '\nfrom m2_luwu_host import lease_snapshot\n'
    if 'affinity' in features:
        src = sources['controller.py']
        start = src.index('                posture_cpu =')
        stop = src.index('                self.step()', start)
        sources['controller.py'] = src[:start] + src[stop:]
        for worker in ('run', 'run_speech'):
            key = '        def ' + worker + '():\n'
            access = replace_once(access, key, key + '            self.' + worker +
                                  '_cpu = partition(os)\n')
        access += '\nimport os\nfrom m2_luwu_host import partition\n'
    sources['motion_access.py'] = access
    if 'warm' in features:
        src = sources['controller.py']
        start = src.index('                # Use spare budget')
        stop = src.index('                if need_warm:', start)
        sources['controller.py'] = src[:start] + (
            '                self._warm_tick += 1\n'
            '                need_warm = warm_due(self._warm_tick, self.action_preparation is not None, deadline - now)\n'
        ) + src[stop:] + '\nfrom m2_luwu_host import warm_due\n'
    sources['m2_luwu_host.py'] = Path(__file__).read_text()
    out.mkdir(exist_ok=False)
    for name, source in sources.items():
        compile(source, name, 'exec')
        (out / name).write_text(source)
    return {name: sha256(src.encode()).hexdigest() for name, src in sources.items()}
