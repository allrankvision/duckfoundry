"""Synthetic MCU/host evidence including failures and interval edges."""

import unittest
from types import SimpleNamespace as NS

from m2_rt_review import MAGIC, check_periodic, clock_slots, decode_rt


class Ledger(unittest.TestCase):
    def setUp(self):
        self.c = {"first_seq": 3000, "last_seq": 3010, "packets": 5, "notify_drops": 0}
        self.d = {"primary": 0, "other": 0, "first": None, "failures": {}}
        self.w = [0] * 142
        self.w[:15] = [MAGIC, 5, 5, 0, 0, 0, 0, 0, 0x40100, 0, 1711, 0, 0, 10, 10]

    def read(self):
        return decode_rt(self.w, self.c, self.d)

    def test_calendar(self):
        rows = self.read()["channels"]
        rows["state"]["accepted"] = 180001
        for name, n in [
            ("pair", 1800),
            ("raw", 9001),
            ("diagnostics", 18000),
            ("voltage", 1801),
            ("boot_pd", 1800),
        ]:
            rows[name]["planned"] = n
        self.assertFalse(check_periodic(rows))
        rows["raw"]["planned"] = 8999
        self.assertEqual(list(check_periodic(rows)), ["raw"])

    def test_clean(self):
        self.assertEqual(self.read()["channels"]["state"]["accepted"], 10)

    def test_recovery(self):
        self.w[11] = 1
        self.w[15:18] = [2, 1, 1]
        self.w[78:82] = [3004, 0x030300, 512 << 16, 1711 << 16 | 262]
        self.assertEqual(self.read()["primary_events"][0]["last"], "accepted")
        self.w[80] = 200 << 16
        with self.assertRaises(ValueError):
            self.read()

    def test_overwrite(self):
        self.w[1] = 7
        self.w[3:7] = [2, 3001, 13, 3]
        self.assertEqual(self.read()["first_overwrite"]["batch"], 3)
        self.w[1] -= 1
        with self.assertRaises(ValueError):
            self.read()

    def test_reject(self):
        self.c["notify_drops"] = self.w[12] = self.d["other"] = 1
        self.d.update(
            first={"seq": 3007, "channel": "pair", "reason": "capacity"},
            failures={"pair": {"capacity": 1}},
        )
        self.w[43:48] = [1, 0, 2, 1, 0]
        self.w[126:130] = [3007, 0x03030306, 64 << 16 | 20, 1683 << 16 | 580]
        self.assertEqual(self.read()["final_events"][0]["bytes"], 580)
        self.w[126] = 3010
        with self.assertRaises(ValueError):
            self.read()

    def test_corrupt(self):
        for index, value in [
            (0, 0),
            (1, 5.0),
            (2, 6),
            (3, 1),
            (5, 1),
            (7, 1),
            (12, 1),
            (13, 11),
            (15, 1),
            (16, 1),
            (17, 1),
            (78, 3001),
            (126, 3002),
            (141, -1),
        ]:
            with self.subTest(index=index):
                saved = self.w[index]
                self.w[index] = value
                with self.assertRaises(ValueError):
                    self.read()
                self.w[index] = saved

    def test_edges(self):
        tx = [
            NS(source=seq, mode=0, begin=i * 20000000)
            for i, seq in enumerate([2999, 3002, 3007, 3008, 3012])
        ]
        t = {"first": 1501, "last": 1504, "sends": 3, "skipped": 1}
        m = clock_slots(t, tx, 1500, 1506)
        self.assertEqual(
            m["missing_ranges"], [[1500, 1500], [1502, 1502], [1505, 1505]]
        )
        self.assertEqual(m["missing"], 3)
        tx[2].source = 3003
        with self.assertRaises(ValueError):
            clock_slots(t, tx, 1500, 1506)
