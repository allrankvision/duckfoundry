import unittest

from m2_router_stats import bounds, review


class RouterStats(unittest.TestCase):
    samples = (
        (0, 0, 1, 2, 700, 0, 0, 22),
        (1, 2, 3, 2, 700, 262, 2, 284),
        (2, 4, 5, 2, 956, 262, 2, 284),
        (3, 6, 7, 2, 962, 262, 2, 284),
    )

    def test_offset_and_delayed_count(self):
        self.assertEqual(bounds(self.samples), [(0, 0), (6, 262), (0, 6)])
        # A stream that began before the first sample has unknown offset.
        self.assertEqual(
            bounds([(0, 1, 2, 2, 700, 262, 2, 284), (1, 4, 5, 2, 956, 262, 2, 284)]),
            [(0, 262)],
        )

    def test_generation_and_order(self):
        for pos, value in [
            (0, 3),
            (1, 0),
            (2, 5),
            (3, 3),
            (4, True),
            (4, 699),
            (5, 263),
            (6, 0),
            (7, 285),
        ]:
            samples = list(self.samples)
            row = list(samples[1])
            row[pos] = value
            samples[1] = tuple(row)
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                bounds(samples)
        with self.assertRaises(ValueError):
            bounds([(0, 1, 2, 1, 0, 0, 0, 0), (1, 3, 4, 1, 300, 262, 2, 262)])

    def test_delayed_count_is_not_queue_occupancy(self):
        data = b"""statcount,3
snapshot,0,0,1,1,0,0,0,0
snapshot,1,5,6,1,0,256,1,256
snapshot,2,7,8,1,0,256,1,256
accepted,0,256,2
ingress,1,1,1,1,256
drain,1,3,1,256,0
"""
        last = review(data)[-1]
        self.assertEqual((last["low"], last["buffer_max"]), (256, 0))
        for a, b in [
            (b"statcount,3", b"statcount,2"),
            (b"256,2\n", b"256,10\n"),
            (b"8,1,0", b"8,1,200"),
        ]:
            with self.assertRaises(ValueError):
                review(data.replace(a, b))
