"""M2I1: synthetic first incidents, two-pass integrity and host join."""

import struct
import unittest
from types import SimpleNamespace as NS

import m2_capture_reader as binding
import m2_host_timing as host
import m2_incident_reader as ring
from test_m2_pages import Server


def words():
    # Pick one command every other tick. A final rejection after tick 157155
    # reaches the supervisor one tick later, immediately followed by recovery.
    raw = [ring.MAGIC, 40, 18, 40, 157156, 1, 157168, 183000]
    cmd, source, check = 20, 1000, 11000
    for i, seq in enumerate(range(157129, 157169)):
        start = 20000 + i * 10000
        got = i % 2
        raw.extend(
            [
                seq,
                start,
                start + 1,
                start + 2,
                start + 3,
                start + 4,
                start + 5,
                got,
                cmd + 1 if got else 0,
                start - 12000 if got else 0,
                start - 300 if got else 0,
                cmd,
                source,
                check,
                5 + got * 2,
                0,
                0,
                157155 if seq >= 157156 else 0,
            ]
        )
        if got:
            cmd += 1
            source, check = start - 12000, start + 5
    return raw


ATTEMPTS = [{"seq": 157155, "reason": 3, "channel": 0}]


def read(raw, attempts=ATTEMPTS):
    return ring.decode(raw, [0] * 8, attempts, {})


class IncidentTests(unittest.TestCase):
    def test_late_rejection_with_earlier_successful_retry(self):
        retry = [{"seq": 3977, "reason": i, "channel": 0} for i in (3, 0)]
        info = read(words(), retry + ATTEMPTS)
        self.assertEqual((info["observed_refusal"], info["trigger"]), (157155, 157156))
        self.assertTrue(info["refusal_tick_in_window"])
        self.assertFalse(info["eligible_for_acceptance"])
        with self.assertRaisesRegex(ValueError, "wrong refusal"):
            read(words(), retry)
        with self.assertRaisesRegex(ValueError, "wrong refusal"):
            read(words(), retry[:1] + ATTEMPTS)

    def test_wrong_clock_session_or_order_is_not_usable(self):
        raw = words()
        for i in (0, 1, 2, 3, 4, 5, 6, 7, *range(8, 26)):
            with self.subTest(index=i):
                broken = raw.copy()
                # Violate a structural invariant, not just change a timestamp
                # within the same interval.
                broken[i] = 0xFFFFFFFF if i != 7 else 157150
                with self.assertRaises(ValueError):
                    read(broken)
        for i in (8 + 18 * 5 + 11, 8 + 18 * 5 + 12, 8 + 18 * 5 + 13, 8 + 18 * 29 + 17):
            broken = raw.copy()
            broken[i] = 0
            with self.assertRaises(ValueError):
                read(broken)
        with self.assertRaises(ValueError):
            read(raw[:-1])

    def test_wrap_order_and_replacement_at_exact_limit(self):
        r = read(words())["rows"][1]
        r = r._replace(
            check=20000,
            prior_source=(-55000) & ring.MASK,
            prior_check=0,
            source=3000,
            command=r.prior + 2,
            batch=2,
        )
        self.assertEqual(ring.reason(r), ring.REPLACED | ring.OLD | ring.GAP)
        self.assertEqual(ring.reason(r._replace(prior_source=r.prior_source + 1)), 18)
        self.assertEqual(ring.reason(r._replace(source=r.prior_source)), 62)
        self.assertEqual(ring.reason(r._replace(command=0, prior=ring.MASK)), 6)

    def test_only_chosen_dispatch_is_joined(self):
        info = read(words())
        rows = info["rows"]
        events = [
            NS(outcome=host.PUBLISHED, source=r.seq, sample_us=r.sample)
            for r in rows
            if r.seq != 157155
        ]
        events.append(
            NS(outcome=host.SENT, source=157125, sample_us=1000, command=20, ordinal=1)
        )
        for r in rows:
            if r.batch:
                events.append(
                    NS(
                        outcome=host.SENT,
                        source=r.seq - 2,
                        sample_us=r.source,
                        command=r.command,
                        ordinal=r.command,
                    )
                )
        joint = ring.correlate(events, info)
        self.assertEqual(len(joint["selected"]), 20)
        self.assertEqual(joint["unseen"], [157155])
        self.assertFalse(joint["eligible_for_acceptance"])
        for wrong in (
            events[:-1],
            events + events[-1:],
            events + [NS(outcome=host.PUBLISHED, source=157155, sample_us=1)],
        ):
            with self.assertRaises(ValueError):
                ring.correlate(wrong, info)
        events[0].sample_us += 1
        with self.assertRaises(ValueError):
            ring.correlate(events, info)

    def test_capture_uses_original_deadline_and_rechecks_marker(self):
        class Extra(Server):
            ring_reads = 0

            def call(self, route, arg, timeout):
                if route == "duck_m2_page":
                    _, _, ordinal, index, count = struct.unpack("<4s16sIII", arg)
                    if index >= ring.OFFSET:
                        assert ordinal == len(self.packets) + 1 and 0 < timeout <= 0.2
                        self.packets.append((index, count))
                        self.ring_reads += 1
                        if fail == "deadline":
                            self.at = 15
                        if fail == "marker":
                            self.bound[7] += 1
                        start = index - ring.OFFSET
                        body = raw[start : start + count]
                        if fail == "second" and self.ring_reads > 19:
                            body[-1] ^= 1
                        return arg + struct.pack(f"<{count}I", *body).ljust(160, b"\0")
                return super().call(route, arg, timeout)

        raw = words()
        raw[4:6] = [0, 0]
        raw[7] = raw[6]
        for i in range(8 + 17, len(raw), 18):
            raw[i] = 0
        for fail in ("", "deadline", "second", "marker"):
            with self.subTest(failure=fail):
                server = Extra()
                cap = binding.Capture(
                    server.c,
                    lambda server=server: server.at,
                    lambda server=server: server.boot,
                    capacity=4,
                    with_incident=True,
                )
                server.c.feedback.seq = 183350
                if fail:
                    with self.assertRaises((TimeoutError, ValueError)):
                        cap.collect(paged=True)
                    self.assertFalse(hasattr(cap, "_board"))
                    self.assertTrue(cap.trace.read_finished)
                else:
                    data = cap.collect(paged=True)
                    self.assertEqual(data["incident"]["words"], raw)
                    self.assertEqual(server.ring_reads, 38)
                    self.assertEqual(server.packets[-2:], [(3239, 14), (3239, 1)])
                    data["incident"]["decoded"]["rows"].clear()
                    self.assertEqual(len(cap._incident["rows"]), 40)
                with self.assertRaisesRegex(ValueError, "spent capture"):
                    cap.collect(paged=True)


if __name__ == "__main__":
    unittest.main()
