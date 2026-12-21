"""Small standalone counterexamples. No archived app or model required."""

import threading
import unittest
from collections import deque
from types import SimpleNamespace as NS

import m2_cpu_load as cpu
import m2_shadow_events as trace
import m2_source_age as age
from m2_sustain_host import queue_phases


class CPUPulseTests(unittest.TestCase):
    def test_lock_and_budget(self):
        c = NS(lock=threading.RLock(), trace_cycle=5)
        for case in cpu.CASES:
            marker = cpu.pulse(case, c, 3032, 1)
            end = marker["released"]
            data = {
                "case": case,
                "handlers": [[3032, 5, 0, end]],
                "stall_ms": 1,
                "trigger_seq": 3032,
            }
            compute = {5: (5, "model", 0, end, marker["thread_ns"])}
            cpu.validate(marker, data, compute)
            self.assertFalse(c.lock._is_owned())
            for field, value in (
                ("case", "handler"),
                ("source", 3031),
                ("held", not marker["held"]),
                ("cycle", 8),
                ("thread_ns", 999999),
                ("begin", end),
                ("value", marker["value"] + 1),
                ("request", 1.0),
                ("released", end + 1),
            ):
                with (
                    self.subTest(case=case, field=field),
                    self.assertRaises(ValueError),
                ):
                    cpu.validate({**marker, field: value}, data, compute)
            with self.assertRaises(ValueError):
                cpu.validate(None, data, compute)
            with self.assertRaises(ValueError):
                cpu.validate(marker, {"case": "baseline"}, compute)


class EventTests(unittest.TestCase):
    def stream(self):
        log = trace.Events(deque(maxlen=1), 1)
        log.append({"cycle": 1, "kind": "tick", "ns": 4, "mode": "shadow", "epoch": 0})
        log.append(
            {
                "cycle": 1,
                "kind": "inference",
                "ns": 5,
                "model": trace.MODEL,
                "source_seq": 1,
                "obs": [0.0] * 61,
                "raw_action": [1.0] * 14,
                "filtered_action": [2.0] * 14,
                "policy_targets": [3.0] * 15,
            }
        )
        log.append(
            {
                "cycle": 1,
                "kind": "submit",
                "ns": 6,
                "epoch": 0,
                "source_seq": 1,
                "command_mode": 0,
                "target": [3.0] * 15,
            }
        )
        return log

    def test_rolling_and_full(self):
        a = self.stream()
        self.assertEqual(len(a), 1)
        events = list(trace.read(a.seal(1)))
        self.assertEqual([e["kind"] for e in events], list(trace.KINDS))
        self.assertEqual(events[1]["policy_targets"], events[2]["target"])
        self.assertEqual(events[1]["filtered_action"], [2.0] * 14)
        with self.assertRaises(ValueError):
            a.seal(2)
        a.append({"kind": "tick"})
        with self.assertRaises(ValueError):
            a.seal(1)

    def test_invalid_binary(self):
        raw = bytes(self.stream().seal(1))
        for i in (
            0,
            4,
            8,
            trace.HEAD.size,
            trace.HEAD.size + 1,
            trace.HEAD.size + trace.HEADER.size - 1,
        ):
            with self.subTest(i=i), self.assertRaises(ValueError):
                list(trace.read(raw[:i] + bytes([raw[i] ^ 1]) + raw[i + 1 :]))
        with self.assertRaises(ValueError):
            list(trace.read(raw + b"extra"))


class SourceAgeTests(unittest.TestCase):
    def setUp(self):
        self.sent = NS(
            source=3000,
            command=1,
            sample_us=120,
            rx_ns=76_000_000,
            point=76_200_000,
            outcome=age.host.SENT,
        )
        self.queue = [["state", 3000, 120, 1_200_000, 75_900_000, True]]
        self.mcu = (
            b"tick,110,3000,120,121,0,0,0,1,1\nrx,75119,1,120,0\n"
            b"tick,75120,3001,75120,75120,1,1,120,1,1\n"
        )

    def test_three_boundaries(self):
        events = age.decisions([self.sent], self.queue, self.mcu)
        result = age.summary(events)
        self.assertEqual(events[0]["at_rx_us"], 74999)
        self.assertEqual(events[0]["at_check_us"], 75000)
        self.assertEqual(result["missed_at_mcu_rx"], 1)
        self.assertEqual(result["submission_flags"], 1)
        self.assertEqual(result["application_flags"], 0)
        self.assertFalse(result["eligible_for_acceptance"])

    def test_source_pair(self):
        for a, b in (
            (b",120,121", b",121,121"),
            (b",120,0", b",121,0"),
            (b",1,120,1", b",2,120,1"),
            (b"75119", b"75121"),
        ):
            with self.subTest(a=a), self.assertRaises(ValueError):
                age.decisions([self.sent], self.queue, self.mcu.replace(a, b))

    def test_pending_command_overwritten_by_stop(self):
        raw = self.mcu.split(b"tick,75120")[0] + b"rx,75121,2,0,1\nstop,75130,2,2\n"
        events = age.decisions([self.sent], self.queue, raw)
        self.assertIsNone(events[0]["at_check_us"])
        self.assertEqual(age.summary(events)["selected"], 0)


class QueueTailTests(unittest.TestCase):
    def setUp(self):
        self.raw = (
            b"tick,10,3000,20,22,1,1,8,1,1\n"
            b"try,22,3000,0,1,0,4,0,8,0,0,0,0,3,262,23\n"
            b"try,24,3000,0,2,1024,0,0,8,4,0,0,0,0,262,25\n"
            b"tick,30,3001,40,41,0,0,0,1,0\n"
            b"try,42,3001,0,1,1024,0,0,8,6,0,0,0,0,262,43\n"
        )
        self.rx = ["state", 3000, 20, 100, 105, True]
        self.tail = ["state", 3001, 40, 201, 207, True]

    def split(self, queue, last=3000, returned=200):
        return queue_phases(queue, "state", [(3000, 20)], returned, last, self.raw)

    def test_post_stop_only(self):
        queue = [self.rx, self.tail]
        self.assertEqual(self.split(queue), ([self.rx], [self.tail]))
        for stop in (201, 203, 208):
            with self.assertRaises(ValueError):
                self.split(queue, returned=stop)
        with self.assertRaises(ValueError):
            self.split(queue, last=3001)

    def test_missing_duplicate_or_mismatched_dispatch(self):
        for queue in (
            [self.rx],
            [self.tail],
            [self.rx, self.rx],
            [self.rx, self.tail, self.tail],
        ):
            with self.assertRaises(ValueError):
                self.split(queue)
        for key, value in enumerate(("wrong", 3002, 41, 210, None, False)):
            row = self.tail.copy()
            row[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.split([self.rx, row])
