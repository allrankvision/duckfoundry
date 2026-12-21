"""Synthetic M2W4 images. Expected retention is specified by the test."""

import json
import unittest

if __package__:
    from . import m2_pool_reader as pool
    from . import m2_window_reader as legacy
else:
    import m2_pool_reader as pool
    import m2_window_reader as legacy

MASK = 0xFFFFFFFF
SHAPE = 0x40100


def fixture(spec, keep=None, start=1000):
    """spec contains (seq, channel, reasons), including ordinary successes."""
    rt = [0x4D325131] + [0] * 141
    rt[8] = SHAPE
    rt[10] = 400
    marker = [
        0x4D324231,
        1,
        2,
        3,
        4,
        17,
        0,
        (start - 1) & MASK,
        2999,
        0,
        2000000,
        2000000,
        0,
        0,
    ]
    w = [0x4D325734] + [0] * 1735
    n = [0, 0]
    if keep is None:
        keep = (96, 96)
    clock = start
    written = [0, 0]
    for seq, ch, why in spec:
        lane = int(bool(ch))
        size = 128
        count = len(why)
        pos = 13 + 5 * ch
        for i, v in enumerate(
            (1, not why[-1], count - 1, why[0] == 3, count > 1 and not why[-1])
        ):
            rt[pos + i] += v

        def room(reason):
            return 65535 if reason in (1, 2) else 0 if reason == 3 else 256

        def event(j, base, cap, seq=seq, ch=ch, count=count, why=why, size=size):
            if rt[j] < cap:
                k = base + 4 * rt[j]
                rt[k : k + 4] = [
                    seq,
                    ch + (count << 8) + (why[0] << 16) + (why[-1] << 24),
                    room(why[0]) + (room(why[-1]) << 16),
                    (400 << 16) + (size if any(x not in (1, 2) for x in why) else 0),
                ]
            rt[j] += 1

        if not ch and why[0]:
            event(11, 78, 12)
        if why[-1]:
            event(12, 126, 4)
        group = []
        for index, reason in enumerate(why, 1):
            row = [
                seq,
                ch + (index << 8) + (reason << 16),
                17,
                clock & MASK,
                (clock + 20) & MASK,
            ]
            if reason in (1, 2):
                row.extend([0] * 13)
            else:
                marker[9] += 1
                q = 4 if reason == 3 else 3
                row.extend(
                    [
                        17,
                        (clock + 10) & MASK,
                        room(reason) + (size << 16),
                        SHAPE,
                        0x03040000 + q * 257,
                        *([clock & MASK] * 8),
                    ]
                )
            clock += 100
            group.append(row)
        if not why[0]:
            continue
        if n[lane] < keep[lane]:
            for row in group:
                slot = 95 - written[1] if lane else written[0]
                i = 8 + slot * 18
                w[i : i + 18] = row
                written[lane] += 1
        else:
            w[2 + lane] += len(group)
            w[4 + lane] += 1
            w[6 + lane] = w[6 + lane] or seq
        n[lane] += 1
    w[1] = written[0] + 256 * written[1]
    assert len(w) == 1736 and sum(written) <= 96
    return w, rt, marker


def full():
    return fixture(
        [
            (3000, 0, [3, 1, 0]),
            (3000, 2, [3, 0]),
            (3001, 0, [0]),
            (3001, 7, [3]),
            (3002, 0, [3]),
        ],
        start=MASK - 150,
    )


def aux_overflow():
    spec = []
    for i in range(49):
        spec.extend([(3000 + i, 0, [0]), (3000 + i, 2, [3, 0] if i < 48 else [3])])
    return fixture(spec, (0, 48))


class PoolTest(unittest.TestCase):
    def check_bad(self, data, source, index, value):
        values = [part[:] for part in data]
        values[source][index] = value
        with (
            self.subTest(source=source, index=index, value=value),
            self.assertRaises(ValueError),
        ):
            pool.decode(*values)

    def test_complete_wrap_and_reverse(self):
        w, r, m = full()
        out = pool.decode(w, r, m)
        self.assertTrue(out["complete_details"])
        self.assertFalse(out["eligible_for_acceptance"])
        self.assertEqual(json.loads(json.dumps(out)), out)
        self.assertEqual((out["calls"], out["failures"], m[9]), (8, 5, 7))
        rows = [w[8 + i * 18 : 26 + i * 18] for i in (0, 1, 2, 95, 94, 93, 3)]
        old = legacy.decode(
            [0x4D325731, 96, 18, 8, 5, 7, 0, 0]
            + [word for row in rows for word in row],
            r,
        )
        self.assertEqual(out["attempts"], old["attempts"])
        self.assertEqual(out["omitted_rows"], [0, 0])

    def test_no_exceptions(self):
        out = pool.decode(*fixture([(3000, 0, [0])]))
        self.assertEqual(out["attempts"], [])
        self.assertEqual(out["calls"], 1)
        self.assertFalse(out["eligible_for_acceptance"])

    def test_structural_corruption(self):
        data = full()
        for i, v in [
            (0, 0x4D325733),
            (1, 65536),
            (1, 97),
            (1, 0x0160),
            (2, 1),
            (7, 3001),
            (8, False),
            (9, 0x30200),
            (10, 99),
            (100, 1),
            (1735, -1),
            (8 + 95 * 18 + 1, 0x30100),
        ]:
            self.check_bad(data, 0, i, v)
        for source in range(3):
            bad = [a[:] for a in data]
            bad[source].pop()
            with self.assertRaises(ValueError):
                pool.decode(*bad)
        for s, t in ((0, 3), (94, 95)):
            w, r, m = full()
            a, b = 8 + s * 18, 8 + t * 18
            w[a : a + 18], w[b : b + 18] = w[b : b + 18], w[a : a + 18]
            with self.assertRaises(ValueError):
                pool.decode(w, r, m)

    def test_session_and_mixed_summary(self):
        data = full()
        for i in (0, 5, 8, 9, 10, 11, 12, 13):
            self.check_bad(data, 2, i, data[2][i] ^ 1)
        for i in (0, 8, 9, 11, 12, 13, 14, 15, 16, 17, 78, 79, 80, 81, 126):
            self.check_bad(data, 1, i, data[1][i] ^ 1)
        with self.assertRaises(ValueError):
            pool.decode(data[0], aux_overflow()[1], data[2])
        with self.assertRaises(ValueError):
            pool.decode(data[0], data[1], aux_overflow()[2])

    def test_auxiliary_omitted_loss(self):
        data = aux_overflow()
        out = pool.decode(*data)
        self.assertTrue(out["primary_complete"])
        self.assertFalse(
            out["aux_complete"]
            or out["complete_details"]
            or out["eligible_for_acceptance"]
        )
        self.assertEqual(len(out["attempts"]), 96)
        self.assertEqual(out["omitted_groups"], [0, 1])
        self.assertEqual(out["first_omitted_seq"], [0, 3048])
        for i, v in [
            (1, 95 << 8),
            (3, 2),
            (5, 2),
            (7, 3046),
            (7, 3049),
            (7, 3047),
            (8 + 95 * 18 + 2, 0),
            (8 + 95 * 18 + 1, 0x30202),
        ]:
            self.check_bad(data, 0, i, v)
        for i in (12, 23, 24, 25, 26, 126, 127, 128):
            self.check_bad(data, 1, i, data[1][i] ^ 1)
        self.check_bad(data, 2, 9, data[2][9] - 1)

    def test_primary_rollback(self):
        spec = [(3000, 0, [0]), (3000, 2, [3, 3, 0])]
        spec.extend((3001 + i, 0, [3, 3, 0]) for i in range(31))
        spec.append((3032, 0, [3, 3, 3, 0]))
        w, r, m = fixture(spec, (31, 0))
        out = pool.decode(w, r, m)
        self.assertEqual(out["omitted_rows"], [4, 3])
        self.assertEqual(out["first_omitted_seq"], [3032, 3000])
        self.assertFalse(out["primary_complete"] or out["aux_complete"])
        self.assertEqual(len(out["attempts"]), 93)
        for i, v in ((2, 3), (6, 3031), (1, 93 + 256)):
            self.check_bad((w, r, m), 0, i, v)

    def test_fragment_and_same_seq(self):
        spec = [(3000 + i, 0, [3, 3, 3, 0]) for i in range(23)]
        spec.extend([(3023, 0, [3, 3, 0]), (3023, 2, [3]), (3023, 6, [3, 0])])
        w, r, m = fixture(spec, (24, 1))
        out = pool.decode(w, r, m)
        self.assertEqual(out["omitted_rows"], [0, 2])
        self.assertEqual(out["first_omitted_seq"], [0, 3023])
        self.assertEqual(out["attempts"][-1]["channel"], 2)
        w, r, m = fixture(spec[:-1])
        self.assertTrue(pool.decode(w, r, m)["complete_details"])

    def test_omitted_lock_and_marker_count(self):
        spec = [(3000 + i, 0, [3, 3, 3, 0]) for i in range(24)]
        spec.append((3024, 0, [1]))
        data = fixture(spec, (24, 0))
        out = pool.decode(*data)
        self.assertEqual(out["calls"], 97)
        self.assertEqual(data[2][9], 96)
        self.assertEqual(out["first_omitted_seq"], [3024, 0])
        self.assertFalse(out["primary_complete"])
        self.assertTrue(out["aux_complete"])
        self.check_bad(data, 2, 9, 97)
        self.check_bad(data, 2, 9, 95)

    def test_first_oversized_group_leaves_hole(self):
        spec = [(3000 + i, 0, [3, 3, 3, 0]) for i in range(23)]
        spec.extend([(3023, 0, [3, 0]), (3023, 2, [3, 3, 0]), (3023, 6, [3])])
        data = fixture(spec, (24, 0))
        out = pool.decode(*data)
        self.assertEqual(out["omitted_groups"], [0, 2])
        self.assertEqual(out["omitted_rows"], [0, 4])
        self.assertEqual(len(out["attempts"]), 94)
        self.check_bad(data, 0, 8 + 94 * 18, 1)
        # A lone one-row omission could not have filled the two free slots.
        with self.assertRaises(ValueError):
            pool.decode(*fixture(spec[:-2] + [spec[-1]], (24, 0)))

    def test_bad_retry_shapes_and_late_start(self):
        for spec in [
            [(3000, 0, [0]), (3000, 3, [3, 3, 3, 0])],
            [(3000, 0, [0]), (3000, 2, [1, 0])],
            [(3000, 0, [3]), (3000, 2, [3]), (3001, 0, [0])],
        ]:
            with self.assertRaises(ValueError):
                pool.decode(*fixture(spec))
        w, r, m = aux_overflow()
        self.check_bad((w, r, m), 0, 8 + 95 * 18 + 4, 7000)
        self.check_bad((w, r, m), 0, 8 + 94 * 18 + 3, 1)


if __name__ == "__main__":
    unittest.main()
