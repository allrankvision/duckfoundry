"""Synthetic paged M2W4 diagnostics. No devices, sockets or exported traces."""

import struct
import unittest
from collections import Counter
from unittest.mock import patch

import m2_capture_reader as binding
import m2_pool_reader as pool
import m2_window_reader as legacy
from test_m2_pages import Server
from test_m2_pool_reader import aux_overflow, full


def setup_capture(image=full, *, incident=True):
    server = Server()
    cap = binding.Capture(
        server.c,
        lambda: server.at,
        lambda: server.boot,
        capacity=4,
        with_incident=incident,
    )
    server.c.feedback.seq = 183350
    if image:
        words, rt, marker = image()
        marker[1:5] = server.bound[1:5]
        server.bound = marker
        server.counters = dict(enumerate(rt + words, 135))
    else:
        # Simulate an old image padded to the fixed M2W4 span. The mock
        # must let the host reach its own magic check.
        for i in range(277, 2013):
            server.counters.setdefault(i, 0)
    return server, cap


def flip(packet, index):
    return packet[:index] + bytes([packet[index] ^ 1]) + packet[index + 1 :]


class PoolCaptureTests(unittest.TestCase):
    def assert_no_export(self, cap):
        self.assertFalse(hasattr(cap, "_board"))
        self.assertFalse(hasattr(cap, "_incident"))
        # The missing paired read must fail before looking at any output path.
        with self.assertRaisesRegex(ValueError, "missing paired read"):
            cap.export(None)

    def assert_spent(self, server, cap):
        count = len(server.packets)
        self.assert_no_export(cap)
        for diagnostic in (True, False):
            with self.assertRaisesRegex(ValueError, "spent capture"):
                cap.collect(paged=True, diagnostic=diagnostic)
        self.assertEqual(count, len(server.packets))
        self.assertFalse(server.reads)

    def test_round_trip_with_and_without_omissions(self):
        for image in (full, aux_overflow):
            with self.subTest(image=image.__name__):
                b, cap = setup_capture(image)
                trace = {}
                result = cap.collect(paged=True, diagnostic=True, trace=trace)
                self.assertEqual(
                    set(result),
                    {"rt", "words", "marker", "decoded", "eligible_for_acceptance"},
                )
                self.assertIs(result["eligible_for_acceptance"], False)
                self.assertIs(result["decoded"]["eligible_for_acceptance"], False)
                words, rt, _ = image()
                self.assertEqual(result["rt"], rt)
                self.assertEqual(result["words"], words)
                self.assertEqual(result["marker"], b.bound)
                self.assertEqual(result["decoded"], pool.decode(words, rt, b.bound))
                self.assertIs(result["decoded"]["complete_details"], image is full)
                self.assertEqual(result["decoded"]["tag"], cap.tag.hex)
                # Exactly two independent full passes over the diagnostics.
                seen = Counter(
                    i for start, n in b.packets for i in range(start, start + n)
                )
                self.assertTrue(all(seen[i] == 2 for i in range(135, 2013)))
                self.assertTrue(all(seen[i] >= 2 for i in range(3239, 3253)))
                self.assertFalse(any(2013 <= i < 3239 or i >= 3253 for i in seen))
                self.assertIsNone(trace["failure"])
                self.assertEqual(
                    [r["page"] for r in trace["checks"] if "page" in r],
                    list(range(1, len(b.packets) + 1)),
                )
                self.assertTrue(cap.trace.read_finished)
                self.assert_spent(b, cap)

    def test_explicit_mode_only(self):
        for incident, opts in (
            (False, {"paged": True}),
            (True, {}),
            (True, {"paged": False}),
            (True, {"paged": 1}),
        ):
            with self.subTest(incident=incident, opts=opts):
                b, cap = setup_capture(incident=incident)
                with self.assertRaises(ValueError):
                    cap.collect(diagnostic=True, **opts)
                self.assertFalse(b.packets or b.reads)
                self.assert_spent(b, cap)

    def test_implicit_readout_paging_cannot_opt_in(self):
        b = Server()
        b.close = lambda: None
        with patch.object(binding.readout, "Readout", return_value=b):
            cap = binding.Capture(
                b.c,
                lambda: b.at,
                lambda: b.boot,
                capacity=4,
                with_incident=True,
                readout_path="mock",
            )
        b.c.feedback.seq = 183350
        with self.assertRaises(ValueError):
            cap.collect(diagnostic=True)
        self.assertFalse(b.packets or b.reads)
        self.assert_spent(b, cap)

    def test_non_boolean_flag(self):
        b, cap = setup_capture()
        with self.assertRaises(ValueError):
            cap.collect(paged=True, diagnostic=1)
        self.assertFalse(b.packets or b.reads)
        self.assert_spent(b, cap)

    def test_terminal_magic_required(self):
        b, cap = setup_capture()

        def disappear(_, req, packet):
            if struct.unpack_from("<II", req, 24) == (3239, 1):
                return flip(packet, 32)
            return packet

        b.fault = disappear
        with self.assertRaisesRegex(ValueError, "capture disappeared"):
            cap.collect(paged=True, diagnostic=True)
        self.assert_spent(b, cap)

    def test_protocols_are_not_interchangeable(self):
        words, rt, _ = full()
        with self.assertRaises(ValueError):
            legacy.decode(words, rt)
        for image, diagnostic in ((full, False), (aux_overflow, False), (None, True)):
            with self.subTest(diagnostic=diagnostic, image=image):
                b, cap = setup_capture(image)
                with self.assertRaises(ValueError):
                    cap.collect(paged=True, diagnostic=diagnostic)
                self.assert_spent(b, cap)

    def test_wrong_tag_even_when_repeated(self):
        b, cap = setup_capture()

        # Echo is genuine. Both copies of the embedded tag describe a different run.
        def wrong_tag(_, req, packet):
            start, count = struct.unpack_from("<II", req, 24)
            if start <= 3240 < start + count:
                return flip(packet, 32 + 4 * (3240 - start))
            return packet

        b.fault = wrong_tag
        with self.assertRaises(ValueError):
            cap.collect(paged=True, diagnostic=True)
        self.assert_spent(b, cap)

    def test_changes_between_passes(self):
        # Include the auxiliary end of the pool and the marker's reconnect field.
        for index in (135 + 10, 277 + 8 + 3, 2012, 3239 + 6):
            with self.subTest(index=index):
                b, cap = setup_capture()
                hits = []

                def mutate(_, req, packet, index=index, hits=hits):
                    start, count = struct.unpack_from("<II", req, 24)
                    if start <= index < start + count:
                        hits.append(index)
                        if len(hits) == 2:
                            return flip(packet, 32 + 4 * (index - start))
                    return packet

                b.fault = mutate
                with self.assertRaises(ValueError):
                    cap.collect(paged=True, diagnostic=True)
                self.assertEqual(hits, [index, index])
                self.assert_spent(b, cap)

    def test_bad_envelope_or_replayed_page(self):
        for replay in (False, True):
            with self.subTest(replay=replay):
                b, cap = setup_capture()
                pages = {}

                def fault(_, req, packet, replay=replay, pages=pages):
                    if replay:
                        return pages.setdefault(req[24:], packet)
                    return flip(packet, 4)

                b.fault = fault
                with self.assertRaises(ValueError):
                    cap.collect(paged=True, diagnostic=True)
                self.assert_spent(b, cap)

    def test_feedback_and_stop_guards_during_read(self):
        for stop in (False, True):
            with self.subTest(stop=stop):
                b, cap = setup_capture()

                def interrupt(_, req, packet, b=b, stop=stop):
                    if stop:
                        b.c.stop_event.set()
                    else:
                        b.at = 0.075
                    return packet

                b.fault = interrupt
                with self.assertRaisesRegex(
                    RuntimeError, "controller stopped" if stop else "stale feedback"
                ):
                    cap.collect(paged=True, diagnostic=True)
                self.assertEqual(len(b.packets), 1)
                self.assert_spent(b, cap)


if __name__ == "__main__":
    unittest.main()
