import unittest

from m2_poll_schedule import audit, phases


class PollSchedule(unittest.TestCase):
    def test_strict_start_inclusive_finish(self):
        for start in (0, 3, 9, 13):
            for gap in (0, 1, 3, 9, 10, 11, 22):
                for cost in (0, 1, 10):
                    slots = {t % 10 for t in range(start + 1, start + gap - cost + 1)}
                    self.assertEqual(phases(start, start + gap, 10, cost), len(slots))
        for args in [(1, 0), (-1, 2), (0, 1, 0), (0, 1, 1, -1)]:
            with self.assertRaises(ValueError):
                phases(*args)

    def test_handoffs_and_pauses(self):
        data = audit()
        self.assertFalse(data["hardware_clearance"])
        totals = data["totals"]
        self.assertEqual(totals["batches"], 46)
        self.assertEqual(totals["events"], 2316)
        self.assertEqual(totals["gap_us"], {0: 2203, 1: 113})
        self.assertEqual(totals["fits_by_cost_us"], {0: 113, 1: 0, 10: 0, 100: 0})
        self.assertEqual(totals["phase_cases"], 2316000)
        pauses = totals["paused_pairs"]
        self.assertEqual(pauses["link_paused"], [0] * 10)
        self.assertEqual(len(pauses["rx_paused"]), 10)
        self.assertTrue(all(9 <= n <= 16 for n in pauses["rx_paused"]))
