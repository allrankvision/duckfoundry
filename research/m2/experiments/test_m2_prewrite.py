"""Fabricated monotonic timestamps only."""

import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from m2_echo_review import check_prewrite, host
from verify_m2_stream import prewrite_trial


class Prewrite(unittest.TestCase):
    def test_original_gate_reentered_only_when_due(self):
        for policy in ("observe", "recheck"):
            fb = NS(seq=3032)
            clock = NS(
                next_ns=10, ready=lambda now, fb=fb: fb if now < 75000000 else None
            )
            log = prewrite_trial(clock, policy, 0)
            with patch(
                "verify_m2_stream.time.monotonic_ns", side_effect=[12, 75000000]
            ):
                self.assertIs(clock.ready(9), fb)
                self.assertIs(clock.ready(10), None if policy == "recheck" else fb)
                self.assertIsNone(clock.ready(75000001))
            self.assertEqual(log["decision"], 10)
            self.assertEqual(log["rejected"], policy == "recheck")

    def setUp(self):
        self.log = {
            "policy": "recheck",
            "source": 3032,
            "decision": 10,
            "start": 12,
            "check": 75000000,
            "rejected": True,
            "delay_ms": 65,
        }
        self.r = NS(
            kind=host.TX,
            point=10,
            source=3032,
            rx_ns=0,
            gate=8,
            release_lo=76000000,
            ordinal=4,
            outcome=host.REJECTED,
            command=0,
            begin=0,
            end=0,
        )
        self.follow = NS(
            kind=host.TX, point=80000000, source=3040, outcome=host.SENT, ordinal=7
        )

    def read(self, **kw):
        return check_prewrite(
            [self.r, self.follow],
            self.log | kw,
            "recheck",
            {3: (1, 75000001, 75000001, 75000002)},
            [
                {
                    "host_order": 4,
                    "command": 3,
                    "source": 3032,
                    "mcu_rx_age_us": 82000,
                    "overwritten": True,
                }
            ]
            if self.r.command
            else [],
        )

    def test_exact_limit(self):
        self.assertIsNone(self.read()["write_age_ns"])
        for kw in (
            {"rejected": False},
            {"decision": 11},
            {"check": 74999999},
            {"start": 9},
            {"delay_ms": 80},
            {"source": 3033},
            {"rejected": 1},
        ):
            with self.assertRaises(ValueError):
                self.read(**kw)

    def test_no_replay(self):
        self.follow.source = 3032
        with self.assertRaises(ValueError):
            self.read()

    def test_age_can_cross_limit_after_check(self):
        self.r.outcome = host.SENT
        self.r.command = 3
        self.r.begin = 75000000
        self.r.end = 75000003
        self.log.update(check=74999999, rejected=False)
        self.assertEqual(self.read()["write_age_ns"], 75000001)
        self.r.begin = 74999998
        with self.assertRaises(ValueError):
            self.read()
