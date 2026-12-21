"""Synthetic Router stats only."""

import unittest
from unittest.mock import Mock

import m2_router_pair as router


def sample(count, rate=1000000):
    return {
        "protocol": "reliable",
        "sessions": 1,
        "m2_pair_v1": {"run": "A" * 26, "mcu": 7, "router": 8, "rate": rate},
        "current": dict(
            zip(router.COUNTERS, (1, 0, 0, count, count, count, count), strict=True)
        ),
    }


class Pair(unittest.TestCase):
    def test_read_once(self):
        first = sample(1)
        bridge = Mock()
        bridge.call.return_value = first
        self.assertEqual(router.read(bridge), first)
        bridge.call.assert_called_once_with("$/serial/stats", timeout=0.2)
        bridge.call.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            router.read(bridge)
        self.assertEqual(bridge.call.call_count, 2)

    def test_changes(self):
        first = sample(1)
        self.assertEqual(router.bracket(first, sample(2)), (1000000, (7, 8)))
        for key, value in (
            ("run", "B" * 26),
            ("rate", 2000000),
            ("router", 9),
            ("mcu", 0),
            ("mcu", True),
            ("router", 2**32),
        ):
            last = sample(2)
            last["m2_pair_v1"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                router.bracket(first, last)
        for change in (
            {"sessions": 2},
            {"sessions": True},
            {"protocol": "raw"},
            {"m2_pair_v1": None},
            {"current": None},
        ):
            with self.assertRaises(ValueError):
                router.bracket(first, sample(2) | change)
        for key in router.COUNTERS:
            last = sample(2)
            last["current"][key] = 2 if key.startswith("baud") else 0
            with self.assertRaises(ValueError):
                router.bracket(first, last)
        with self.assertRaises(ValueError):
            router.bracket(first, first)
        del first["m2_pair_v1"]
        with self.assertRaises(ValueError):
            router.snapshot(first)
