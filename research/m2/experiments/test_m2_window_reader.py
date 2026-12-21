import unittest

from m2_window_reader import decode, read_frozen

GEOMETRY = (4 << 16) | 256


def sample():
    # Primary hit full queue, then write-mutex timeout, then success after ACK.
    words = [0x4D325731, 96, 18, 3, 2, 3, 0, 0]
    words += [
        3001,
        0x30100,
        0,
        0xFFFFFF00,
        0xFFFFFF80,
        0,
        0xFFFFFF40,
        128 << 16,
        GEOMETRY,
        0x03040404,
        45,
        900,
        20,
        880,
        2,
        874,
        0,
        30,
    ]
    words += [3001, 0x10200, 0, 800, 1800] + [0] * 13
    words += [
        3001,
        0x00300,
        0,
        1900,
        2000,
        0,
        1950,
        (128 << 16) | 256,
        GEOMETRY,
        0x03040303,
        47,
        902,
        21,
        902,
        2,
        874,
        0,
        30,
    ]
    rt = [0x4D325131] + [0] * 141
    rt[8:18] = [GEOMETRY, 0, 2300, 1, 0, 1, 1, 2, 1, 1]
    rt[78:82] = [3001, 0x30300, 256 << 16, (2300 << 16) | 128]
    return words, rt


class WindowReaderTest(unittest.TestCase):
    def test_wrap_and_missing_snapshot(self):
        words, rt = sample()
        words[18:20] = [0xFFFFFFFF, 0xFFFFFFFF]
        rows = decode(words, rt)["attempts"]
        self.assertEqual(rows[0]["snapshot"]["writable"], 0)
        self.assertIsNone(rows[1]["snapshot"])
        self.assertEqual(rows[2]["snapshot"]["writable"], 256)

    def test_frozen(self):
        words, rt = sample()
        addresses = []

        def read(i):
            addresses.append(i)
            return words[i - 277]

        self.assertEqual(read_frozen(read, rt), decode(words, rt))
        self.assertEqual(addresses, list(range(277, 277 + len(words))) * 2)
        stream = iter(words + words[:-1] + [99])
        with self.assertRaisesRegex(ValueError, "unstable"):
            read_frozen(lambda _: next(stream), rt)
        words[5] = 97
        addresses.clear()
        with self.assertRaises(ValueError):
            read_frozen(read, rt)
        self.assertEqual(len(addresses), 8)

    def test_corruption(self):
        for source, indices in [
            (
                0,
                [
                    0,
                    1,
                    2,
                    3,
                    4,
                    5,
                    6,
                    7,
                    8,
                    9,
                    10,
                    13,
                    15,
                    16,
                    17,
                    27,
                    31,
                    45,
                    46,
                    49,
                    52,
                    59,
                ],
            ),
            (1, [0, 8, 9, 11, 12, 13, 14, 15, 16, 17, 78, 79, 80, 81]),
        ]:
            for i in indices:
                data = sample()
                data[source][i] ^= 1
                with (
                    self.subTest(source=source, index=i),
                    self.assertRaises(ValueError),
                ):
                    decode(*data)
        for i, value in [
            (0, False),
            (3, -1),
            (8, 2**32),
            (14, 0),
            (27, 0x40200),
            (30, 3400),
            (54, 44),
            (55, 899),
            (61, 29),
        ]:
            words, rt = sample()
            words[i] = value
            with self.subTest(index=i), self.assertRaises(ValueError):
                decode(words, rt)

    def test_secondary_loss(self):
        words, rt = sample()
        words[3:6] = [2, 1, 1]
        words = words[:26]
        words[9] = 0x3010C
        rt[11:18] = [0, 1, 1, 1, 0, 0, 0]
        rt[73:82] = [1, 0, 0, 1, 0, 0, 0, 0, 0]
        rt[126:130] = [3001, 0x0303010C, 0, (150 << 16) | 128]
        self.assertEqual(decode(words, rt)["attempts"][0]["channel"], 12)
        rt[128] = 65535
        with self.assertRaises(ValueError):
            decode(words, rt)

    def test_ordinary_success(self):
        words, rt = sample()
        rt[11:18] = [0, 0, 1, 1, 0, 0, 0]
        rt[78:82] = [0] * 4
        result = decode(words[:3] + [1, 0, 0, 0, 0], rt)
        self.assertIsNone(result["session"])
        self.assertEqual(result["attempts"], [])


class IdleCollectionTest(unittest.TestCase):
    def setUp(self):
        from threading import Event, Lock
        from types import SimpleNamespace

        self.words, self.rt = sample()
        self.time = 10.0
        self.calls = []
        self.c = SimpleNamespace(
            mode="shadow",
            arm_pending=False,
            stop_event=Event(),
            lock=Lock(),
            feedback=SimpleNamespace(seq=183350, enabled=False),
            rx_time=self.time,
            bridge=SimpleNamespace(call=self.call),
        )

    def call(self, name, index, timeout):
        self.assertFalse(self.c.lock.locked())
        self.assertEqual(name, "duck_m2_read")
        self.assertTrue(0 < timeout <= 0.2)
        self.calls.append(index)
        return self.rt[index - 135] if index < 277 else self.words[index - 277]

    def collect(self):
        from m2_window_reader import collect_idle

        return collect_idle(self.c, lambda: self.time)

    def test_exact_word_order(self):
        data = self.collect()
        self.assertEqual((data["words"], data["rt"]), (self.words, self.rt))
        self.assertEqual(
            self.calls,
            list(range(135, 277))
            + list(range(277, 277 + len(self.words))) * 2
            + list(range(135, 277)),
        )

    def test_not_ready(self):
        for item, key, value in [
            (self.c, "mode", "live"),
            (self.c, "arm_pending", True),
            (self.c.feedback, "enabled", True),
            (self.c.feedback, "seq", 183349),
            (self.c, "rx_time", 9.92),
            (self.c, "rx_time", 11.0),
        ]:
            old = getattr(item, key)
            setattr(item, key, value)
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                self.collect()
            setattr(item, key, old)
        self.c.stop_event.set()
        with self.assertRaises(RuntimeError):
            self.collect()
        self.assertFalse(self.calls)

    def test_mid_read_and_deadline(self):
        for mode, expected in (
            ("arm", RuntimeError),
            ("rewind", RuntimeError),
            ("deadline", TimeoutError),
            ("mutate", ValueError),
        ):

            def change(*args, mode=mode, **kwargs):
                value = self.call(*args, **kwargs)
                if len(self.calls) == 151:
                    if mode == "arm":
                        self.c.arm_pending = True
                    elif mode == "rewind":
                        self.c.feedback.seq -= 1
                    elif mode == "deadline":
                        self.time += 15
                        self.c.rx_time = self.time
                    else:
                        self.rt[0] = 0
                return value

            self.setUp()
            self.c.bridge.call = change
            with self.subTest(mode=mode), self.assertRaises(expected):
                self.collect()
            if mode != "mutate":
                self.assertEqual(len(self.calls), 151)

    def test_budget_edges(self):
        from m2_window_reader import collect_idle

        for n, count in [(35, 1560), (45, 1920), (96, 3756)]:
            for delta in (-1, 0, 1):
                self.setUp()
                self.words = self.words[:3] + [2 * n, n, n, 0, 0]
                for i in range(n):
                    self.words += [3001 + i, 0x10101, 0, i, i] + [0] * 13
                self.rt[11:23] = [0, n, n, n, 0, 0, 0, n, 0, 0, 0, 0]
                self.rt[78:82] = [0] * 4
                for i in range(4):
                    self.rt[126 + 4 * i : 130 + 4 * i] = [
                        3001 + i,
                        0x1010101,
                        0xFFFFFFFF,
                        0,
                    ]

                def timed(*args, delta=delta, count=count, **kwargs):
                    value = self.call(*args, **kwargs)
                    self.time = (
                        10 + (15_000_000 + delta) * len(self.calls) / count / 1e6
                    )
                    self.c.rx_time = self.time
                    return value

                self.c.bridge.call = timed
                trace = {}
                with self.subTest(rows=n, delta=delta):
                    if delta < 0:
                        collect_idle(self.c, lambda: self.time, trace=trace)
                    else:
                        with self.assertRaises(TimeoutError):
                            collect_idle(self.c, lambda: self.time, trace=trace)
                    self.assertEqual(len(self.calls), count)
                    self.assertIsNone(trace["checks"][-1]["index"])
                    self.assertAlmostEqual(
                        trace["end"] - trace["start"], 15 + delta / 1e6
                    )
                    self.assertEqual(
                        trace["failure"], None if delta < 0 else "TimeoutError"
                    )

    def test_trace_failure(self):
        from types import SimpleNamespace

        from m2_window_reader import collect_idle

        def blocked(timeout):
            self.time += timeout
            return False

        for cause in (
            "controller lock timeout",
            "controller stopped",
            "stale feedback",
            "mixed sessions",
            "unstable M2W1",
            "M2Q1 changed during window read",
        ):
            self.setUp()
            total = 284 + 2 * len(self.words)

            def inject(*args, total=total, cause=cause, **kwargs):
                value = self.call(*args, **kwargs)
                if len(self.calls) == total:
                    if cause == "controller stopped":
                        self.c.stop_event.set()
                    elif cause == "stale feedback":
                        self.time += 0.08
                    elif cause.startswith("M2Q1"):
                        return value + 1
                if cause.startswith("unstable") and len(self.calls) == 143 + len(
                    self.words
                ):
                    return value + 1
                return value

            if cause.startswith("controller lock"):
                self.c.lock = SimpleNamespace(acquire=blocked)
            if cause == "mixed sessions":
                self.words[28] += 1
            self.c.bridge.call = inject
            trace = {}
            with self.subTest(cause=cause):
                with self.assertRaises((RuntimeError, TimeoutError, ValueError)):
                    collect_idle(self.c, lambda: self.time, trace=trace)
                self.assertEqual(trace["detail"], cause)
                last = trace["checks"][-1]
                if cause.startswith("controller lock"):
                    self.assertEqual(last["lock_end"] - last["lock_start"], 15)
                    self.assertNotIn("call_start", last)
                elif cause in ("controller stopped", "stale feedback"):
                    self.assertIsNone(last["index"])
                    self.assertIn("call_end", trace["checks"][-2])
