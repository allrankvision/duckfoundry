import itertools
import unittest
from types import SimpleNamespace as NS

from m2_rt_slots import earliest, windows


class SlotTest(unittest.TestCase):
    def test_complete_empty_and_guard(self):
        frames = [NS(seq=i, ns=k * 9) for k, i in enumerate((1, 2, 3, 6, 8))]
        spans = windows(frames, 1, 4)
        self.assertEqual(spans, [(9, 27), None, (27, 36)])
        self.assertEqual(earliest(spans, 27, 1)["min_missed"], 1)
        self.assertEqual(earliest(spans, 28, 1)["min_missed"], 2)
        with self.assertRaises(ValueError):
            windows(frames[:-1], 1, 4)
        with self.assertRaises(ValueError):
            windows(frames[::-1], 1, 4)

    def test_all_small_schedules(self):
        # Enumerate independent feasible decision times and skipped intervals.
        for widths in itertools.product((1, 2, 3), repeat=4):
            cuts = list(itertools.accumulate(widths, initial=0))
            spans = list(itertools.pairwise(cuts))
            options = [[None, *range(a, b + 1)] for a, b in spans]
            scores = [0] * 6
            for plan in itertools.product(*options):
                chosen = [t for t in plan if t is not None]
                gap = min((b - a for a, b in itertools.pairwise(chosen)), default=5)
                for step in range(min(5, gap) + 1):
                    scores[step] = max(scores[step], len(chosen))
            for step, count in enumerate(scores):
                self.assertEqual(earliest(spans, step)["min_missed"], 4 - count)
