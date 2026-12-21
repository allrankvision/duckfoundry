"""Offline thread attribution controls."""

import unittest
from threading import Thread
from unittest.mock import Mock

from m2_thread_identity import inventory, summarize


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.events = {}
        for tid, role in enumerate(("control", "speech", "lease"), 1):
            worker = Mock(spec=Thread, native_id=tid)
            worker.name = "policy50"
            self.events[role] = [(worker, tid, t * 20000000) for t in range(3)]
        self.queries = [self.events["lease"][0][0]] * 3

    def test_same_name_and_rate(self):
        data = summarize(self.events, self.queries)
        self.assertEqual(data["control"]["native_id"], 1)
        self.assertEqual(data["speech"]["native_id"], 2)
        self.assertEqual(data["speech"]["median_ms"], 20)
        self.assertEqual(data["speech"]["lightweight_queries"], 0)

    def test_shared_id(self):
        self.events["speech"] = self.events["control"]
        with self.assertRaises(ValueError):
            summarize(self.events, self.queries)

    def test_reused_id(self):
        self.events["control"][1] = (Mock(native_id=1), 1, 20000000)
        with self.assertRaises(ValueError):
            summarize(self.events, self.queries)

    def test_missing_role(self):
        self.events["speech"] = []
        with self.assertRaises(ValueError):
            summarize(self.events, self.queries)

    def test_wrong_caller(self):
        with self.assertRaises(ValueError):
            summarize(self.events, self.queries + [self.events["control"][0][0]])

    def test_archive_unresolved(self):
        self.assertEqual(inventory()["unknown"], 32)
        self.assertIsNone(inventory()["control_tid"])
