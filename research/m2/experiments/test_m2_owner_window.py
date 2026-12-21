import unittest

from m2_owner_window import classify, synthetic


def tick(now, *commands):
    return (now, now, now, now, [(now, c, 2999 + c, s) for c, s in commands])


class OwnerWindow(unittest.TestCase):
    def test_exact_boundary_and_replacement(self):
        result = classify(
            [
                tick(1),
                tick(10, (1, 2)),
                tick(75001),
                tick(75002),
                tick(75003, (2, 3)),
                tick(75004, (3, 75000)),
            ]
        )
        self.assertEqual(
            result,
            {
                "no_basis": 1,
                "no_packet": 1,
                "late_swap": 1,
                "fresh_swap": 1,
                "after": 2,
                "incoming": 1,
            },
        )

    def test_not_every_arrival_is_used(self):
        result = classify([tick(75010, (1, 10), (2, 75001))])
        self.assertEqual(result["incoming"], 0)
        self.assertEqual(result["after"], 0)

    def test_counter_shift_preserves_history(self):
        rows = [tick(1), tick(8, (2, 2), (3, 5))]
        offset, out = synthetic(rows, (1, 1))
        self.assertEqual(offset, 1)
        self.assertEqual(out[1][-1], [(8, 1, 3001, 2), (8, 2, 3002, 5)])
        self.assertEqual(rows[1][-1][0][1], 2)

    def test_do_not_repair_missing_or_unexplained_commands(self):
        for rows in (
            [],
            [tick(3, (2, 1))],
            [tick(5, (1, 1), (3, 3))],
            [tick(5, (1, 1), (1, 1))],
        ):
            with self.assertRaises(ValueError):
                synthetic(rows, (0, 0))
