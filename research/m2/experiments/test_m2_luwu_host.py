"""Run in an isolated Python interpreter with the archived host (no Bridge)."""
from dataclasses import replace
from itertools import product
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import m2_luwu_host as variant


class HostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        out = Path(cls.tmp.name) / 'stage'
        for i, enabled in enumerate(product((False, True), repeat=3)):
            chosen = {x for x, on in zip(sorted(variant.VARIANTS), enabled) if on}
            variant.stage(out if all(enabled) else out.with_name(str(i)), chosen)
        sys.path[:0] = list(map(str, [out, variant.HOST, variant.RELEASE]))
        cls.addClassCleanup(sys.path.__delitem__, slice(3))
        import posture_controller, motion_access, wire, controller
        for mod in (posture_controller, motion_access, controller):
            if Path(mod.__file__).parent != out:
                raise AssertionError('run in a fresh Python process')
        cls.motion = motion_access
        cls.c = posture_controller.PostureController(None, data_dir=cls.tmp.name)
        cls.good = wire.Feedback(3, 32767, 200, 2000000, 1999900, 100, 8000,
                                 10000, 4200, 0, 0, 0, (0, 0, 9.8), (0, 0, 0),
                                 *[(0.,) * 15] * 3)
        cls.c.filtered = {'grav': [0., 0., -1.]}

    def test_variants(self):
        with self.assertRaises(ValueError):
            variant.stage(Path(self.tmp.name) / 'invalid', ['extra'])
        with self.assertRaises(FileExistsError):
            variant.stage(Path(self.tmp.name) / 'stage', [])
        for tick in range(1, 101):
            self.assertEqual(variant.warm_due(tick, False, .013), tick % 10 == 0)
            self.assertTrue(variant.warm_due(tick, True, .009))
            self.assertFalse(variant.warm_due(tick, True, .008))
            self.assertFalse(variant.warm_due(tick, False, .012))
        for cpus, expect in [({2, 4, 6, 8}, 4), ({0}, None), ({0, 2}, None)]:
            api = Mock()
            api.sched_getaffinity.side_effect = [cpus, {expect}]
            self.assertEqual(variant.partition(api), expect)
            if expect is None:
                api.sched_setaffinity.assert_not_called()
            else:
                api.sched_setaffinity.assert_called_once_with(0, {expect})
        self.assertIsNone(variant.partition(SimpleNamespace()))
        api = Mock()
        api.sched_getaffinity.return_value = set(range(4))
        api.sched_setaffinity.side_effect = OSError
        self.assertIsNone(variant.partition(api))

    def test_original_guards_and_consumers(self):
        c = self.c
        ages = (0., .149, .151)
        samples = [None, self.good, replace(self.good, flags=0),
                   replace(self.good, flags=7), replace(self.good, flags=1),
                   replace(self.good, mask=32766), replace(self.good, mask=0),
                   replace(self.good, command_age_us=150001)]
        with patch('time.monotonic', return_value=10.0):
            for fb, age, mode, case in product(samples, ages, ['hold', 'policy', 'off', 'posture_v1'], range(12)):
                c.feedback, c.rx_time, c.mode = fb, 10 - age, mode
                c._servo_feedback_history.clear()
                if case in (1, 2):
                    c._servo_feedback_history.append((199, 1990000, 9.9 if case == 1 else 9.8, 32767))
                c.fault_hold = case == 3
                c.stall.phase = 'retreat' if case == 4 else 'idle'
                c._arm_deadline = 11. if case == 5 else None
                c.kick_until = {6: 9., 7: 11.}.get(case, 0.)
                c.kick_side = 'right' if case != 7 else 'left'
                c._imu_load_failed = case == 8
                c.sitstand_phase = 'sit' if case == 9 else 'idle'
                c.bridge_recovery = case == 10
                c.forward_avoidance = SimpleNamespace(status=lambda: {'enabled': True, 'forward_ready': False}) if case == 11 else None
                full, brief = c.status(), variant.lease_snapshot(c)
                for k, val in brief.items():
                    if isinstance(val, dict):
                        self.assertEqual(val, {key: full[k][key] for key in val}, k)
                    else:
                        self.assertEqual(val, full[k], k)
                def decisions(snapshot):
                    a = self.motion.MotionAccess(c)
                    return (a.movement_state(snapshot), self.motion.command_link_ready(snapshot),
                            self.motion.feedback_ready(snapshot, (34,)),
                            self.motion.feedback_ready(snapshot, self.motion.LEG_IDS))
                self.assertEqual(decisions(full), decisions(brief))

    def test_actual_tick_and_custom_provider(self):
        c = self.c
        c.mode, c.feedback, c.rx_time = 'off', self.good, time.monotonic()
        c.forward_avoidance = None
        access = self.motion.MotionAccess(c)
        with patch.object(self.motion, 'lease_snapshot', wraps=variant.lease_snapshot) as capture:
            access.tick(speech=False)
            access.speech_mouth.deadline = 1
            access.tick_speech()
            self.assertEqual(capture.call_count, 2)
        with patch.object(c, 'status', return_value={'custom': 1}):
            self.assertEqual(variant.lease_snapshot(c), {'custom': 1})


def benchmark():
    HostTests.setUpClass()
    try:
        c = HostTests.c
        c.feedback, c.mode = HostTests.good, 'off'
        for i in range(500):
            c.rx_times.append(time.monotonic())
            c.rx_intervals.append(10.)
        a = HostTests.motion.MotionAccess(c)
        results = {'full': [], 'lease': []}
        for rep in range(22):
            for kind in (['full', 'lease'] if rep % 2 else ['lease', 'full']):
                fn = variant.lease_snapshot if kind == 'lease' else lambda x: x.status()
                with patch.object(HostTests.motion, 'lease_snapshot', fn):
                    for _ in range(500):
                        c.rx_time = time.monotonic()
                        start = time.perf_counter_ns()
                        a.tick(speech=False)
                        ns = time.perf_counter_ns() - start
                        if rep >= 2:
                            results[kind].append(ns)
        for name, data in results.items():
            data.sort()
            print(json.dumps(dict(mode=name, n=len(data), unit='us', **{
                q: data[int(len(data)*f)-1] / 1000 for q, f in
                [('p50', .5), ('p99', .99), ('p999', .999), ('maximum', 1)]})))
    finally:
        HostTests.doClassCleanups()


if __name__ == '__main__':
    if sys.argv[1:] == ['--benchmark']:
        benchmark()
    else:
        unittest.main()
