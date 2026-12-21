"""Only fabricated monotonic events. No device or router required."""

import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from m2_echo_review import check_spacing, host, paused_take
from verify_m2_stream import space_idle


class Spacing(unittest.TestCase):
    def test_wait_then_reenter_original_dispatch(self):
        for policy in ("decision", "return"):
            current = [10]
            calls = []
            c = NS(_send_motion_locked=lambda *args, calls=calls: calls.append(args))
            clock = NS(
                dispatch=lambda now, c=c: (
                    c._send_motion_locked(NS(seq=3032), 0, []) or 0
                )
            )
            with patch(
                "verify_m2_stream.time.monotonic_ns", lambda current=current: current[0]
            ):
                log = space_idle(clock, c, policy, 0)
                self.assertEqual(clock.dispatch(10), 0)
                current[0] += 13999999
                self.assertEqual(clock.dispatch(10), int(policy == "return"))
                self.assertEqual(len(calls), 1 if policy == "return" else 2)
                current[0] += 1
                self.assertEqual(clock.dispatch(current[0]), 0)
                self.assertEqual(len(calls), len(log["returns"]))
                self.assertEqual(log["pause"], [3032, 10, 10])

    def test_trace_binding(self):
        a = NS(
            kind=host.TX,
            outcome=host.SENT,
            command=1,
            source=3032,
            attempt=10,
            begin=12,
            end=24000020,
            release_hi=24000021,
        )
        b = NS(
            kind=host.TX,
            outcome=host.SENT,
            command=2,
            source=3036,
            attempt=38000022,
            begin=38000023,
            end=38000026,
            release_hi=38000028,
        )
        log = {
            "policy": "return",
            "delay_ms": 24,
            "pause": [3032, 13, 24000013],
            "returns": [24000022, 38000029],
        }
        self.assertEqual(
            check_spacing([a, b], log, "return")["next_after_return_ns"], 14000001
        )
        for change in (
            {"returns": [24000020, 38000029]},
            {"returns": [24000022]},
            {"pause": [3034, 13, 24000013]},
            {"delay_ms": 36},
            {"pause": [3032, 1, 24000013]},
            {"policy": "decision"},
        ):
            self.assertRaises(ValueError, check_spacing, [a, b], log | change, "return")
        b.attempt -= 1
        self.assertRaisesRegex(
            ValueError, "early dispatch", check_spacing, [a, b], log, "return"
        )

    def test_old_age_survives_overwrite(self):
        spacing = {"paused_command": 18, "paused_source": 3032}
        events = {
            "tick": [
                (100000, 3037, 100000, 100001, 1, 17, 30000, 1, 1),
                (110000, 3038, 110000, 110001, 2, 19, 90000, 1, 1),
            ],
            "rx": [(100084, 18, 50000, 0)],
        }
        hit = {
            "source": 3032,
            "command": 18,
            "tick": None,
            "overwritten": True,
            "mcu_rx_age_us": 50084,
        }
        result = paused_take(spacing, events, [hit])
        self.assertEqual((result["old_us"], result["new_us"]), (80001, 20001))
        self.assertEqual(result["after_previous_take_us"], 84)
        for key, value in [("tick", 3038), ("source", 3031), ("mcu_rx_age_us", 50083)]:
            self.assertRaises(
                ValueError, paused_take, spacing, events, [hit | {key: value}]
            )
