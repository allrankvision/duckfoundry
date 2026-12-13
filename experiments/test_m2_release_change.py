import unittest
import numpy as np
from m2_release_change import compare_release_images


class Appearance(unittest.TestCase):
    def test_small_subject_and_controls(self):
        ref = np.zeros((100, 100), dtype=np.uint8)
        moved = ref.copy()
        moved[10:40, 10:40] = 100
        for frames, want in [
            ([moved, moved], 'localized_change'),
            ([ref, ref], 'no_confirmed_change'),
            ([moved, ref], 'no_confirmed_change'),
            ([ref+100, ref+100], 'no_confirmed_change'),
            ([], 'missing_post_release')
        ]:
            rows = [(dict(earliest_s=t, latest_s=t+.01), frame)
                    for t, frame in zip((-.1, .2, .45), [ref]+frames)]
            self.assertEqual(compare_release_images(rows, [.1,.1,.9,.9])['status'], want)
