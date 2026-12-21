import unittest
from types import SimpleNamespace

from m2_stock_compact import Journal, instrument

BODY = """def send(self,fb,command_mode,target):
        self.bridge.notify('duck_command', encode_command(self.seq, fb.sample_us, command_mode, target))"""


class CompactTests(unittest.TestCase):
    def setUp(self):
        self.journal = Journal(1, iter(range(6)).__next__)
        scope = {"journal": self.journal, "encode_command": lambda *args: args}
        exec(instrument(BODY), scope)  # noqa: S102 - literal fixture
        self.send = scope["send"]
        self.output = []
        self.ctrl = SimpleNamespace(
            seq=7,
            mode="shadow",
            bridge=SimpleNamespace(notify=lambda *args: self.output.append(args)),
        )
        self.fb = SimpleNamespace(seq=8, sample_us=99)

    def test_inline_admission_and_timestamps(self):
        from threading import RLock

        body = BODY.replace(
            "        self.bridge",
            "        self.seq = (self.seq+1)&0xffffffff\n        self.bridge",
        )
        ns = [1000]

        def encode(*args):
            ns[0] += 11
            return args

        def notify(*args):
            ns[0] += 37
            self.output.append(args)

        scope = {"encode_command": encode}
        exec(instrument(body, inline=True), scope)  # noqa: S102 - literal fixture
        c = self.ctrl
        c.lock = RLock()
        c.bridge.notify = notify
        log = Journal(1, lambda: ns[0])

        def send(cmd=0):
            scope["send"](c, self.fb, cmd, [])

        with c.lock, self.assertRaises(RuntimeError):
            send()
        c._m2_compact = SimpleNamespace(tag=None, log=log)
        with c.lock, self.assertRaises(RuntimeError):
            send()
        c._m2_compact.tag = bytes(range(16))
        with self.assertRaises(RuntimeError):
            send()
        with c.lock, self.assertRaises(RuntimeError):
            send(1)
        c.mode = "hold"
        with c.lock, self.assertRaises(RuntimeError):
            send()
        self.assertEqual((c.seq, log.count, self.output), (7, 0, []))
        c.mode = "shadow"
        with c.lock:
            send()
        self.assertEqual(log.records(), [(8, 8, 99, 1000, 1011, 1048, 1)])

    def test_returns(self):
        self.send(self.ctrl, self.fb, 0, [])
        self.assertEqual(self.output, [("duck_command", (7, 99, 0, []))])
        self.assertEqual(self.journal.records(), [(7, 8, 99, 0, 1, 2, 1)])

    def test_overflow_preserves_sends_but_invalidates_report(self):
        for _ in range(2):
            self.send(self.ctrl, self.fb, 0, [])
        self.assertEqual(len(self.output), 2)
        with self.assertRaisesRegex(ValueError, "overflow"):
            self.journal.records()

    def test_failure_propagates(self):
        def fail(*args):
            raise TimeoutError

        self.ctrl.bridge.notify = fail
        with self.assertRaises(TimeoutError):
            self.send(self.ctrl, self.fb, 0, [])
        self.assertEqual(self.journal.records(), [(7, 8, 99, 0, 1, 2, 0)])

    def test_refuse_other_modes(self):
        for mode, cmd in [("shadow", 1), ("hold", 0)]:
            self.ctrl.mode = mode
            with self.assertRaises(RuntimeError):
                self.send(self.ctrl, self.fb, cmd, [])
        self.assertEqual(self.output, [])
        self.assertEqual(self.journal.records(), [])


class JoinTests(unittest.TestCase):
    def setUp(self):
        from m2_consume_reader import SIGNATURE

        self.words = SIGNATURE + [2, 64, 0, 0, 66]
        self.rows = [(0xFFFFFFFF, 12, 1000, 1, 2, 3, 1), (0, 13, 1200, 4, 5, 6, 0)]
        for i, row in enumerate(self.rows):
            self.words.extend(
                [i + 1, row[0], row[2], 1300 + i, 1300 + i, 1300 + i, 17, 0]
            )
        for i in range(64):
            t = 1500 + i * 10000
            self.words.extend(
                [3 + i, 3000 + i, t, t, t]
                + ([2, 2, 0, t, 3] if not i else [0] * 5)
                + [17]
            )

    def join(self, session=17):
        from m2_stock_compact import correlate

        return correlate(iter(self.rows), self.words, session=session)

    def test_failed_return_does_not_disprove_delivery(self):
        r = self.join()
        self.assertEqual(r["failed_calls"], [0])
        self.assertFalse(r["eligible_for_acceptance"])
        a, b = r["matched"]
        self.assertTrue(a["overwritten"])
        self.assertIsNone(a["adopt_age_us"])
        self.assertEqual(b["adopt_age_us"], 300)
        self.assertFalse(b["returned"])

    def test_bad_record(self):
        for key, val in [(0, 1), (1, 11), (2, 1199), (3, 2), (4, 7), (6, 2)]:
            with self.subTest(key=key):
                old = self.rows[1]
                self.rows[1] = old[:key] + (val,) + old[key + 1 :]
                with self.assertRaises(ValueError):
                    self.join()
                self.rows[1] = old

    def test_binding(self):
        with self.assertRaises(ValueError):
            self.join(18)
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.join()

    def test_exact_age_limit(self):
        for age in (74999, 75000, 75001):
            for i in range(64):
                t = 1200 + age + i * 10000
                self.words[28 + i * 11 : 31 + i * 11] = [t] * 3
            self.words[34] = 1200 + age
            self.assertEqual(
                self.join()["matched"][1]["expiry"],
                "fresh" if age < 75000 else "by_adoption",
            )

    def test_edges_and_interior_across_wrap(self):
        self.rows[1] = (1, 14, 1200, 7, 8, 9, 1)
        self.words[19] = self.words[33] = 1
        self.rows.insert(1, (0, 13, 1100, 4, 5, 6, 1))
        self.rows.insert(0, (0xFFFFFFFE, 11, 900, 0, 0, 1, 1))
        self.rows.extend(
            [(2, 15, 631500, 10, 11, 12, 1), (3, 16, 631501, 13, 14, 15, 1)]
        )
        result = self.join()
        self.assertEqual(
            result["unmatched_position"],
            {
                "leading": [0xFFFFFFFE],
                "interior": [0],
                "trailing": [2, 3],
                "no_anchor": [],
            },
        )
        self.assertEqual(result["source_after_window"], [3])

    def test_no_writes(self):
        self.words[5] = 0
        self.words[9] = 64
        del self.words[10:26]
        self.words[15:20] = [0] * 5
        for i in range(64):
            self.words[10 + i * 11] = i + 1
        result = self.join()
        self.assertEqual(result["unmatched_position"]["no_anchor"], [0xFFFFFFFF, 0])
        self.assertEqual(result["source_after_window"], [])
