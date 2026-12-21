"""Synthetic DISARM dispatch only."""

import unittest
from types import SimpleNamespace as NS

from m2_echo_review import check_batches, compare, host
from verify_m2_stream import gate_idle_echo


class Echo(unittest.TestCase):
    def test_terminal_batch_rebuilt_in_callback_order(self):
        rows = (b"rx,100,1,80,0\nrx,105,2,90,1\ntick,110,3000,111,112,2,2,90,1,1\n"
                b"rx,125,3,111,0\nrx,130,4,0,1\nregistered,132,1,0\nstop,145,4,2\n")
        self.assertEqual(check_batches(rows), 15)
        forged = rows.replace(b"130,4,0,1", b"130,4,0,2").replace(b"145,4,2", b"145,4,3")
        with self.assertRaisesRegex(ValueError, "pending count"):
            check_batches(forged)
        for bad in (
            b"rx\n" + rows,
            rows.replace(b"125,3", b"125,-3"),
            rows.replace(b"2,2,90", b"2,1,80"),
            rows.replace(b"125,3", b"109,3"),
            rows.replace(b"145,4,2", b"145,4,1"),
            rows.replace(b"stop,", b"tick,140,3001,140,140,0,0,0,1,1\nstop,"),
            rows + b"rx,155,5,0,0\n",
            rows.split(b"stop,")[0],
        ):
            with self.assertRaises(ValueError):
                check_batches(bad)

    def test_gate_never_bypasses_original_checks(self):
        ctrl = NS(seq=7)
        clock = NS(ready=lambda now: None if now < 0 else NS(command_seq=now))
        gate_idle_echo(clock, ctrl)
        for n in (-1, 6, 8):
            self.assertIsNone(clock.ready(n))
        self.assertEqual(clock.ready(7).command_seq, 7)
        ctrl.seq = 8
        self.assertIsNone(clock.ready(7))
        self.assertEqual(clock.ready(8).command_seq, 8)

    def test_take_required_even_after_receive(self):
        rows = [
            NS(command=n, source=seq, sample_us=t, outcome=host.SENT)
            for n, seq, t in [(1, 2999, 100), (2, 3000, 200)]
        ]
        ticks = [
            (99, 2999, 100, 101, 0, 0, 0, 1, 0),
            (199, 3000, 200, 201, 0, 0, 0, 1, 1),
        ]
        self.assertEqual(compare(rows, ticks, False)["before_echo_total"], 1)
        with self.assertRaisesRegex(ValueError, "dispatch before echo"):
            compare(rows, ticks, True)
        ticks[1] = (199, 3000, 200, 201, 1, 1, 100, 1, 1)
        self.assertEqual(compare(rows, ticks, True)["before_echo_total"], 0)
        with self.assertRaisesRegex(ValueError, "duplicate tick"):
            compare(rows, ticks + [ticks[0]], True)
        rows[-1].sample_us += 1
        with self.assertRaisesRegex(ValueError, "echo source"):
            compare(rows, ticks, True)
