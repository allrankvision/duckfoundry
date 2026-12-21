import unittest
from types import SimpleNamespace

import m2_refresh_reader as reader


class Refresh(unittest.TestCase):
    def setUp(self):
        self.data = [b"x", b"y"] + [
            reader.request(n + 1, name) for n, name in enumerate(reader.ROUTES)
        ]
        self.frames = []
        for n, name in enumerate(reader.ROUTES, 10):
            self.frames.append(len(self.data))
            self.data.extend([bytes(262 - 6), reader.request(n, name)])
        self.frames.append(len(self.data))
        self.data.append(b"abc")

    def capture(self):
        lines = []
        for i, payload in enumerate(self.data):
            if len(payload) <= 64:
                lines.append(f"shortdata,{i + 1},{payload.hex()}")
            lines.append(f"accepted,{i},{len(payload)},123")
        return (
            "\n".join(lines),
            [SimpleNamespace(size=len(p)) for p in self.data],
            self.frames,
        )

    def test_coverage(self):
        rows = reader.review(*self.capture())
        self.assertEqual([r["segment"] for r in rows], list(range(13, 30, 2)))
        self.assertEqual(rows[-1]["request"], 18)
        self.assertEqual(
            reader.request(10, "duck_command").hex(),
            "94000aaa242f726567697374657291ac6475636b5f636f6d6d616e64",
        )

    def test_wrong_identity(self):
        for i in (2, 12, 28):
            old = self.data[i]
            for pos in (2, -1):
                b = bytearray(old)
                b[pos] ^= 1
                self.data[i] = bytes(b)
                with self.assertRaises(ValueError):
                    reader.review(*self.capture())
            self.data[i] = old

    def test_gaps(self):
        router, segments, frames = self.capture()
        for wrong in (
            frames[:-1],
            frames[1:],
            frames + [frames[-1]],
            frames[:1] + [12] + frames[1:],
        ):
            with self.assertRaises(ValueError):
                reader.review(router, segments, wrong)
        for new in ("", "shortdata,14,", "shortdata,13,ff"):
            with self.assertRaises(ValueError):
                reader.review(router.replace("shortdata,13,", new), segments, frames)

    def test_queue_bounds(self):
        refresh = reader.review(*self.capture())
        a = SimpleNamespace(
            channel=0,
            reason=3,
            seq=3009,
            index=1,
            acknowledged=12,
            queued=3,
            sent=2,
            credit=3,
            size=262,
            room=0,
        )
        (row,) = reader.occupancy(refresh, [a])
        self.assertEqual(row["segments"], [13, 15])
        self.assertEqual(row["sent"], [13])
        self.assertTrue(row["oldest"])
        self.assertEqual(row["room_without_registration"], 512)
        a.credit = 2
        self.assertEqual(
            reader.occupancy(refresh, [a])[0]["room_without_registration"], 256
        )
        a.acknowledged = 29
        self.assertFalse(reader.occupancy(refresh, [a]))
