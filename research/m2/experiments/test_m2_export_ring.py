import json
import threading
import time
import unittest
from collections import deque
from types import SimpleNamespace

from m2_export_probe import compact
from m2_export_ring import SCAN, DeferredTail, extract, freeze, observe, retain_anchor
from test_m2_stock_window import event, window


class RingTest(unittest.TestCase):
    def setUp(self):
        self.snap = window(1, 3)
        self.snap["raw"]["received"] = 3
        self.rows = [event(i) for i in range(1, 24)]
        for r in self.rows[3:]:
            r["rx_ns"] += 190000000
            r["ns"] += 190000000
        self.ctrl = SimpleNamespace(
            lock=threading.RLock(),
            stop_event=threading.Event(),
            generation=1,
            mode="shadow",
            arm_pending=False,
            trace_session="one",
            trace_epoch=2,
            received=23,
            loop_missed=12,
            bad_frames=0,
            gaps=0,
            feedback=SimpleNamespace(seq=23),
            trace_events=deque(self.rows, maxlen=6000),
        )

    def test_cross_boundary(self):
        self.rows[2]["angles"] = tuple(self.rows[2]["angles"])
        self.ctrl.trace_events.append({"kind": "tick"})
        r = extract(self.snap, freeze(self.ctrl), completed_ns=200000000)
        self.assertFalse(r["hardware_clearance"])
        self.assertEqual(r["loop_missed_delta"], 12)
        self.assertEqual(r["summary"]["max_callback_gap_ns"], 200000000)
        self.assertEqual([v[0] for v in r["frames"]], list(range(3, 24)))

    def test_frozen_even_if_ring_wraps(self):
        frozen = freeze(self.ctrl)
        self.ctrl.trace_events.extend([{"kind": "tick"}] * SCAN)
        self.assertEqual(len(extract(self.snap, frozen)["frames"]), 21)
        with self.assertRaisesRegex(ValueError, "tail missing"):
            extract(self.snap, freeze(self.ctrl))

    def test_invalid_or_early(self):
        for patch in (
            {"trace_session": "two"},
            {"trace_epoch": 3},
            {"gaps": 1},
            {"bad_frames": 1},
            {"received": 22},
            {"mode": "off"},
            {"arm_pending": True},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                extract(self.snap, freeze(SimpleNamespace(**(vars(self.ctrl) | patch))))
        for stamp in (0, self.rows[-1]["rx_ns"]):
            with self.assertRaises(ValueError):
                extract(self.snap, freeze(self.ctrl), completed_ns=stamp)

    def test_conflicting_or_invalid(self):
        for index, patch in (
            (2, {"angles": [1] * 15}),
            (10, {"seq": 13}),
            (7, {"enabled": True}),
            (6, {"watchdog": True}),
        ):
            self.ctrl.trace_events[index] = self.rows[index] | patch
            with self.assertRaises(ValueError):
                extract(self.snap, freeze(self.ctrl))
            self.ctrl.trace_events[index] = self.rows[index]

    def test_concurrent_export_boundary(self):
        ctrl = self.ctrl
        ctrl.trace_events = deque(self.rows[:3], maxlen=6000)
        ctrl.received = ctrl.feedback.seq = 3
        ctrl.loop_missed = 0
        begin = threading.Event()
        copied = threading.Event()
        release = threading.Event()

        def producer():
            for i, gate in ((4, begin), (5, release)):
                if not gate.wait(2):
                    return
                row = event(i)
                row["rx_ns"] = time.monotonic_ns()
                with ctrl.lock:
                    row["ns"] = time.monotonic_ns()
                    ctrl.trace_events.append(row)
                    ctrl.received = ctrl.feedback.seq = i
                copied.set()

        def export():
            with ctrl.lock:
                snap = dict(self.snap)
                snap["setup"] = self.snap["setup"] | {"events": list(ctrl.trace_events)}
            begin.set()
            self.assertTrue(copied.wait(2))
            return json.dumps(snap).encode()

        worker = threading.Thread(target=producer)
        worker.start()

        def recover():
            release.set()
            worker.join(2)
            self.assertFalse(worker.is_alive())

        try:
            body, report = observe(ctrl, export, recover)
            self.assertEqual(json.loads(body)["raw"]["mcu_seq"], 3)
            self.assertEqual([r[0] for r in report["frames"]], [3, 4, 5])
            self.assertLessEqual(report["frames"][1][4], report["completed_ns"])
            self.assertGreater(report["frames"][2][3], report["completed_ns"])
        finally:
            begin.set()
            release.set()
            worker.join(2)

    def test_anchor_copy_is_independent(self):
        body, anchor = retain_anchor(self.snap, lambda obj: json.dumps(obj).encode())
        self.snap["setup"]["events"][-1]["seq"] = 500
        self.assertEqual(len(anchor["setup"]["events"]), 1)
        self.assertEqual(
            anchor["setup"]["events"][-1], json.loads(body)["setup"]["events"][-1]
        )

    def test_single_export_and_interrupt(self):
        def export():
            with self.assertRaisesRegex(ValueError, "busy"):
                observe(self.ctrl, self.fail, self.fail)
            return b"invalid"

        with self.assertRaisesRegex(ValueError, "inactive"):
            observe(self.ctrl, export, self.ctrl.stop_event.set)
        self.assertFalse(self.ctrl._m2_observing)
        with self.assertRaisesRegex(ValueError, "inactive"):
            observe(self.ctrl, self.fail, self.fail)

    def test_export_failure_releases(self):
        def error():
            raise OSError("response failed")

        for _ in range(2):
            with self.assertRaises(OSError):
                observe(self.ctrl, error, self.fail)

    def test_defer_output_and_metadata(self):
        obj = window(1, 1201)
        obj["raw"].update(received=1201, detail=["时间", 1.5])
        expected = compact(obj)
        for chunked in (True, False):
            pending = DeferredTail(obj, chunked=chunked)
            obj["raw"]["detail"][0] = "changed"
            self.assertEqual(pending.encode(lambda: None), expected)
            obj["raw"]["detail"][0] = "时间"
            pending.clear()
            with self.assertRaisesRegex(ValueError, "released"):
                pending.encode(lambda: None)

    def test_cancel_during_chunk(self):
        obj = window(1, 1201)
        obj["raw"]["received"] = 1201
        pending = DeferredTail(obj, chunked=True)
        calls = []

        def cancel():
            calls.append(None)
            if len(calls) == 2:
                raise ValueError("stopped")

        with self.assertRaisesRegex(ValueError, "stopped"):
            pending.encode(cancel)
        self.assertEqual(len(calls), 2)

    def test_pending_cleanup(self):
        pending = DeferredTail(self.snap, chunked=True)
        with self.assertRaisesRegex(ValueError, "inactive"):
            observe(self.ctrl, lambda: pending, self.ctrl.stop_event.set)
        self.assertEqual(pending.rows, ())
        self.assertIsNone(pending.anchor)
        self.assertFalse(self.ctrl._m2_observing)

    def test_deferred_boundary(self):
        for chunked in (True, False):
            pending = DeferredTail(self.snap, chunked=chunked)

            def advance():
                last = self.ctrl.trace_events[-1]
                last["ns"] = last["rx_ns"] = time.monotonic_ns()

            body, report = observe(self.ctrl, lambda p=pending: p, advance)
            self.assertEqual(body, compact(self.snap))
            self.assertLess(report["anchor_ready_ns"], report["frames"][-1][3])
            self.assertLessEqual(report["freeze_ns"][-1], report["encode_start_ns"])
            self.assertLessEqual(report["encode_start_ns"], report["completed_ns"])
            self.assertFalse(pending.rows)

    def test_limit(self):
        with self.assertRaisesRegex(ValueError, "tail size"):
            DeferredTail(window(1, 1281), chunked=True)

    def test_encoding_error_releases_all(self):
        self.snap["setup"]["events"][0]["angles"][0] = float("nan")
        pending = DeferredTail(self.snap, chunked=True)

        def advance():
            last = self.ctrl.trace_events[-1]
            last["ns"] = last["rx_ns"] = time.monotonic_ns()

        with self.assertRaisesRegex(ValueError, "Out of range"):
            observe(self.ctrl, lambda: pending, advance)
        self.assertEqual(pending.header, b"")
        self.assertFalse(pending.rows)
        self.assertFalse(self.ctrl._m2_observing)

    def test_wrong_layout(self):
        with self.assertRaisesRegex(ValueError, "layout"):
            DeferredTail(self.snap | {"other": []}, chunked=True)

    def test_no_callback_during_encode(self):
        ctrl = self.ctrl

        def advance():
            ctrl.trace_events[-1]["ns"] = ctrl.trace_events[-1]["rx_ns"] = (
                time.monotonic_ns()
            )

        def after():
            row = event(24)
            row["ns"] = row["rx_ns"] = time.monotonic_ns()
            ctrl.trace_events.append(row)
            ctrl.received = ctrl.feedback.seq = 24
            ctrl.loop_missed += 1

        _, report = observe(
            ctrl,
            lambda: DeferredTail(self.snap, chunked=True),
            advance,
            after_encode=after,
        )
        self.assertEqual(report["encoding_rx_count"], 0)
        self.assertEqual(report["encoding_peak"]["from_seq"], 23)
        self.assertEqual(report["encoding_peak"]["to_seq"], 24)
        self.assertEqual(report["loop_missed_delta"] - report["before_loop_missed"], 1)

    def test_missing_or_changed_frame_rejected(self):
        def before():
            self.ctrl.trace_events[-1]["ns"] = self.ctrl.trace_events[-1]["rx_ns"] = (
                time.monotonic_ns()
            )

        for change, message in [
            (lambda: None, "no feedback"),
            (before, "changed pre-encode"),
        ]:
            with self.assertRaisesRegex(ValueError, message):
                observe(
                    self.ctrl,
                    lambda: DeferredTail(self.snap, chunked=True),
                    before,
                    after_encode=change,
                )
            self.assertFalse(self.ctrl._m2_observing)
