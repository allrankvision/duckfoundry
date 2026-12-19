"""Synthetic transfer and fault tests. No hardware or server required."""

import copy
import unittest

from firmware.posture_journal import PAGE_SIZE, PostureJournal
from m2_journal_review import ranges, review

SESSION = "synthetic"
WRAP = 2**32


def row(i, **kw):
    return {
        "kind": "feedback",
        "epoch": 1,
        "seq": (WRAP - 3 + i) % WRAP,
        "sample_us": (WRAP - 20000 + 10000 * i) % WRAP,
        "imu_us": (WRAP - 20500 + 10000 * i) % WRAP,
        "ns": 10000000 * (1 + i),
        "mask": 32767,
        "watchdog": False,
        "imu_ok": True,
        "servo_errors": [0] * 15,
        "enabled": False,
        **kw,
    }


def mark(journal, i):
    return journal.cursor(SESSION, 1, row(i)["seq"], 0, enabled=False)


def transfer(count):
    j = PostureJournal()
    j.append(row(0))
    before = mark(j, 0)
    for i in range(1, count + 1):
        j.append(row(i))
    after = mark(j, count)
    pages = [j.page(SESSION, a, b) for a, b in ranges(before, after)]
    return before, after, pages


class JournalReviewTests(unittest.TestCase):
    def test_continuous_five_starts_earliest_alarm_and_idle_tail(self):
        j = PostureJournal()
        j.append(row(0))
        before = mark(j, 0)
        for i in range(1, 19301):
            if i % 3860 == 1:
                j.append({"kind": "posture_start"})
            j.append(row(i, servo_errors=[0] * 14 + [2 if i == 5 else 0]))
            j.append({"kind": "posture_support"})
            if i % 2 == 0:
                j.append({"kind": "posture_tx"})
        j.append(row(19301, watchdog=True))
        after = mark(j, 19301)

        def stream():
            for a, b in ranges(before, after):
                yield j.page(SESSION, a, b)

        result = review(before, after, stream())
        self.assertEqual(result["counts"]["posture_start"], 5)
        self.assertEqual(result["counts"]["feedback"], 19301)
        self.assertEqual(result["anomalies"], {"servo_alarm": 1, "bad_feedback": 1})
        self.assertEqual(result["first_servo_alarm"]["codes"][-1], 2)
        self.assertEqual(result["first_servo_alarm"]["index"], 12)
        self.assertFalse(result["real_acceptance"])
        self.assertFalse(result["hardware_clearance"])

    def test_pages_are_exact_and_anchored(self):
        before, after, pages = transfer(2 * PAGE_SIZE + 1)
        self.assertEqual(review(before, after, pages)["anomalies"], {})
        for bad in (
            pages[:-1],
            pages[1:],
            pages[::-1],
            pages + pages[-1:],
            pages[:2] + pages,
        ):
            with self.assertRaises(ValueError):
                review(before, after, bad)
        for field, value in (
            ("start", 0),
            ("stop", 2),
            ("session", "other"),
            ("schema", True),
        ):
            with self.assertRaises(ValueError):
                review(
                    before, after, [pages[0], {**pages[1], field: value}, *pages[2:]]
                )
        for kind in ("duplicate", "missing", "wrong_session", "boolean"):
            bad = copy.deepcopy(pages)
            events = bad[1]["events"]
            if kind == "duplicate":
                events[2] = events[1]
            elif kind == "missing":
                events.pop()
            elif kind == "boolean":
                events[0] = (True, events[0][1])
            else:
                events[1][1]["session"] = "other"
            with self.assertRaises(ValueError):
                review(before, after, bad)

    def test_clock_discontinuity_and_alarm_corruption_do_not_hide_records(self):
        for key, value, reason in (
            ("ns", 85_000_000, "host_gap"),
            ("epoch", 2, "epoch_changed"),
            ("seq", 0, "sequence_gap"),
            ("sample_us", 55000, "sample_gap"),
            ("imu_us", WRAP - 85000, "stale_imu"),
            ("servo_errors", [False] * 15, "unknown_servo_status"),
            ("enabled", 0, "bad_feedback"),
            ("ns", None, "invalid_clock"),
        ):
            a, b, pages = transfer(4)
            pages[1]["events"][0][1][key] = value
            result = review(a, b, pages)
            self.assertEqual(result["counts"]["feedback"], 4)
            self.assertIn(reason, result["anomalies"])
            self.assertEqual(result["first_feedback_issue"]["index"], 1)

    def test_cursor_identity_and_boundary(self):
        a, b, pages = transfer(6)
        for key, value in (
            ("session", "other"),
            ("floor", 2),
            ("torque_off", 0),
            ("end", a["end"]),
            ("seq", True),
        ):
            with self.assertRaises(ValueError):
                review(a, {**b, key: value}, pages)
        out = review(a, {**b, "starts": 2, "bad_frames": 7, "seq": 1}, pages)
        self.assertEqual(
            out["anomalies"],
            {"cursor_mismatch": 1, "start_mismatch": 1, "decode_failures": 7},
        )

    def test_frozen_page_survives_wrap_but_overwritten_range_refused(self):
        j = PostureJournal(PAGE_SIZE)
        j.append(row(0))
        for enabled in (True, 0, None):
            with self.assertRaises(ValueError):
                j.cursor(SESSION, 1, 0, 0, enabled=enabled)
        a = mark(j, 0)
        first = j.page(SESSION, 0, 1)
        for i in range(1, PAGE_SIZE + 1):
            j.append(row(i))
        b = mark(j, PAGE_SIZE)
        self.assertEqual(
            review(a, b, [first, j.page(SESSION, 1, b["end"])])["anomalies"], {}
        )
        j.append(row(PAGE_SIZE + 1))
        for start, stop in ((1, 2), (0, 1), (2, 2), (-1, 1), (True, 3), (2, j.end + 1)):
            with self.assertRaises(ValueError):
                j.page(SESSION, start, stop)
        with self.assertRaisesRegex(ValueError, "overrun"):
            list(ranges(a, mark(j, PAGE_SIZE + 1)))
