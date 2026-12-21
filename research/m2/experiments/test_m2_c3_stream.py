"""Boundary and attribution tests for local receive timing."""

import threading
import unittest
from types import SimpleNamespace

import m2_c3_stream as replay
from m2_read_span import TTL, History, Spans, admissible


class StreamTimingTest(unittest.TestCase):
    def test_split_and_coalesced(self):
        stream = Spans()
        stream.append(1, 3)
        stream.append(98, 7)
        stream.append(2, 15)
        self.assertEqual(stream.consume(21), (3, 7))
        self.assertEqual(stream.consume(42), (7, 7))
        self.assertEqual(stream.consume(101), (7, 15))
        self.assertFalse(stream.blocks)
        for stop in (100, 101, 102):
            with self.assertRaises(ValueError):
                stream.consume(stop)
        with self.assertRaises(ValueError):
            stream.append(1, 14)

    def test_age_and_expiry(self):
        h = History()
        a = 100000000
        self.assertEqual(h.observe(0, a), a)
        self.assertEqual(h.observe(10000, a + 100000000), a + 10509050)
        for offset, ok in [(-1, False), (0, True), (TTL - 1, True), (TTL, False)]:
            self.assertEqual(admissible(a + offset, a), ok)
        self.assertFalse(admissible(a, None))
        # A prior callback outside the half-second window cannot age this one.
        self.assertEqual(h.observe(510001, a + 800000000), a + 800000000)
        for sample, arrival in [(510001, 10**9), (1, 10**9), (510002, 1)]:
            with self.assertRaises(ValueError):
                h.observe(sample, arrival)

    def test_continuous_stream(self):
        h = History()
        for i in range(1200):
            stamp = 1 + i * 10000000
            self.assertEqual(h.observe(1000 + i * 10000, stamp), stamp)
        self.assertLessEqual(len(h.recent), 51)

    def test_blind_spots(self):
        from m2_c3_stream_review import blind_spots

        data = blind_spots()
        self.assertEqual(data["constant"]["old_passed"], 200)
        self.assertEqual(data["step"]["old_refused"], 25)
        self.assertEqual(data["step"]["first_old_passed"], 150)
        self.assertEqual(data["ramp"]["old_passed"], 126)
        self.assertEqual(data["immediate"]["old_refused"], 0)

    def test_retired_origin(self):
        c = SimpleNamespace(generation=1, feedback=SimpleNamespace(seq=8, sample_us=10))
        timer = SimpleNamespace(ready=lambda _: c.feedback)
        meter = replay.Ingress("first", c, timer)
        active = threading.Event()
        active.set()
        link = meter.link = object()
        meter.conn = SimpleNamespace(_transport=link, _is_connected_flag=active)
        meter.pending.value = (8, 10, 100)
        c._m2_origin = meter.bind(c.feedback)
        self.assertIs(timer.ready(100), c.feedback)
        self.assertIsNone(timer.ready(100 + TTL))
        active.clear()
        with self.assertRaises(ValueError):
            timer.ready(101)
        active.set()
        meter.conn._transport = object()
        with self.assertRaises(ValueError):
            timer.ready(101)
        meter.conn._transport = link
        c.generation += 1
        with self.assertRaises(ValueError):
            timer.ready(101)


if __name__ == "__main__":
    unittest.main()
