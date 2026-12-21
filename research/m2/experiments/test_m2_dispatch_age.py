"""Counterexamples for a causal screen on previously published samples."""

import unittest
from types import SimpleNamespace

from m2_dispatch_age import host, predict


def frame(n, sample, rx, send=False):
    return SimpleNamespace(
        outcome=host.SENT if send else host.PUBLISHED,
        command=n,
        source=n,
        sample_us=sample & host.MASK,
        rx_ns=rx,
        point=rx,
    )


class Screen(unittest.TestCase):
    def test_prepublication_delay_and_wrap(self):
        start = host.MASK - 100
        for delta in [0, 1]:
            end = 100000000 + 85005000 - delta
            rows = [
                frame(1, start, 100000000),
                frame(2, start + 10000, end),
                frame(2, start + 10000, end, True),
            ]
            self.assertEqual(
                dict(predict(rows, 0))[2],
                {"source": 2, "anchor": 1, "floor_us": 75000 - delta},
            )
            self.assertLess(dict(predict(rows, 10000))[2]["floor_us"], 75000)

    def test_constant_lag_is_invisible_and_future_cannot_help(self):
        def stream():
            yield frame(1, 1, 900000000)
            yield frame(2, 10001, 910000000)
            yield frame(2, 10001, 910000000, True)
            raise AssertionError("lookahead")

        self.assertEqual(next(predict(stream(), 0))[1]["floor_us"], 0)

    def test_anchor_expiry_and_invalid_clock(self):
        rows = [
            frame(1, 0, 1),
            frame(2, 500001, 700000000),
            frame(2, 500001, 700000000, True),
        ]
        self.assertEqual(dict(predict(rows, 0))[2]["floor_us"], 0)
        for bad in (
            rows[2:],
            rows + [frame(3, 1, 800000000)],
            rows + [frame(3, 500001, 800000000)],
        ):
            with self.assertRaises(ValueError):
                list(predict(bad, 0))


class Join(unittest.TestCase):
    def test_same_command_wrong_tick_or_time(self):
        from unittest.mock import patch

        from m2_dispatch_age import replay, source

        record = {
            "command": 3002,
            "source": 3002,
            "mcu_rx_age_us": 74000,
            "tick": 3030,
            "write_to_take_us": 1000,
            "adopt_age_us": 75001,
            "overwritten": False,
        }

        def review(folder, *, inputs):
            inputs.update(
                data={"queue_trace": True},
                rows=[frame(3002, 1, 1000), frame(3002, 1, 1000, True)],
                files={"queue.json": "[]", "mcu.csv": b""},
                joint={"matched": [record]},
            )

        event = {
            "command": 3002,
            "source": 3002,
            "at_rx_us": 74000,
            "selected": True,
            "tick": 3030,
            "at_check_us": 75002,
        }
        with (
            patch.object(source.stream, "review", review),
            patch.object(source, "decisions", side_effect=lambda *_: [event.copy()]),
        ):
            self.assertEqual(replay(None)[0]["at_take_us"], 75000)
            for key, value in (
                ("tick", 3031),
                ("adopt_age_us", 74999),
                ("source", 3003),
                ("mcu_rx_age_us", 73999),
            ):
                with patch.dict(record, {key: value}), self.assertRaises(ValueError):
                    replay(None)
            record.update(
                overwritten=True, write_to_take_us=None, tick=None, adopt_age_us=None
            )
            event.update(selected=False, at_check_us=None)
            self.assertIsNone(replay(None)[0]["at_take_us"])
