from unittest import TestCase

from m2_rise_sampling import compare_window, review_five_rises, review_transfer_coverage


class RiseSampling(TestCase):
    def test_repeat_needs_low_seat_interval(self):
        score = dict(source="model", hardware_clearance=False, blockers=[],
                     cycles=[dict(start_seq=i, off_seq=i+5) for i in range(0, 30, 6)],
                     free_model_candidate=True, meets_numeric_criteria=True)
        phases = [(i+1, i+4) for i in range(0, 30, 6)]
        acquired = {i: (.45, .47) for i in range(30)}
        windows = [(a, b, [(t, .45, .47) for t in range(a, b+1)])
                   for a, b in [(8, 20), (35, 50), (65, 80), (95, 110), (125, 140)]]

        def run(data, bounds=phases, transfer=8):
            return review_transfer_coverage(score, data, acquired, rise_phases=bounds,
                                            first_transfer_tick=transfer)

        self.assertTrue(run(windows)["free_model_candidate"])
        # Retain the five integration ticks through the transition to HOLD.
        extended = windows.copy()
        extended[1] = (35, 55, windows[1][2] + [(i, .45, .47) for i in range(51, 56)])
        longer = [dict(c) for c in score["cycles"]]
        longer[1]["off_seq"] = 12
        self.assertTrue(review_transfer_coverage(
            dict(score, cycles=longer), extended, acquired, rise_phases=phases,
            first_transfer_tick=8)["free_model_candidate"])
        with self.assertRaisesRegex(ValueError, "outside scored cycle"):
            run(extended)
        windows[3][2][1] = (96, .46, .41)
        result = run(windows)
        self.assertEqual(result["loaded_rise_ticks"][3], [95, 110])
        self.assertTrue(result["rise_audits"][3]["missed_by_acquisition"])
        self.assertFalse(result["free_model_candidate"])
        self.assertTrue(score["free_model_candidate"])
        for a, b in ((97, 110), (95, 109)):
            subset = windows.copy()
            subset[3] = (a, b, [r for r in windows[3][2] if a <= r[0] <= b])
            with self.assertRaisesRegex(ValueError, "incomplete loaded rise"):
                run(subset)
        for invalid in (phases[:4], phases[::-1], [(True, 4), *phases[1:]]):
            with self.assertRaises(ValueError):
                run(windows, invalid)
        for bad in (None, True, 4, 9):
            with self.assertRaises(ValueError):
                run(windows, transfer=bad)

    def test_dense_veto_preserves_original_score(self):
        cycles = [dict(start_seq=j, off_seq=j+3) for j in range(0, 20, 4)]
        score = dict(source="model", hardware_clearance=False, cycles=cycles,
                     blockers=[], free_model_candidate=True, meets_numeric_criteria=True)
        windows = [(j, j+9, [(i, 0.4, 0.5) for i in range(j, j+10)])
                   for j in range(0, 100, 20)]
        acquired = {i: (0.4, 0.5) for i in range(20)}
        self.assertTrue(review_five_rises(score, windows, acquired)["free_model_candidate"])
        failed = dict(score, blockers=["other"])
        self.assertFalse(review_five_rises(failed, windows, acquired)["free_model_candidate"])
        windows[1][2][9] = (29, 0.38544622, 0.51004678)
        result = review_five_rises(score, windows, acquired)
        self.assertEqual(result["blockers"], ["dense_rise_support"])
        self.assertTrue(result["rise_audits"][1]["missed_by_acquisition"])
        self.assertFalse(result["free_model_candidate"] or result["meets_numeric_criteria"])
        self.assertEqual(score["blockers"], [])
        for invalid in (windows[:4], windows[::-1], windows[:1]*5):
            with self.assertRaises(ValueError):
                review_five_rises(score, invalid, acquired)
        with self.assertRaisesRegex(ValueError, "outside scored cycle"):
            review_five_rises(dict(score, cycles=cycles[::-1]), windows, acquired)
        for invalid in (dict(score, source="device"), dict(score, cycles=[]),
                        dict(score, hardware_clearance=True)):
            with self.assertRaises(ValueError):
                review_five_rises(invalid, windows, acquired)

    def setUp(self):
        self.rows = [(i, 0.4, 0.5) for i in range(8, 18)]
        self.ref = {2: (0.4, 0.5), 3: (0.4, 0.5)}

    def review(self):
        return compare_window(self.rows, self.ref, first_tick=8, last_tick=17)

    def test_offset_and_boundary(self):
        r = self.review()
        self.assertFalse(r["hardware_clearance"] or r["missed_by_acquisition"])
        self.assertIsNone(r["first_bad"])
        for tick in range(10, 15):
            with self.subTest(tick=tick):
                self.setUp()
                self.rows[tick - 8] = (tick, 0.39, 0.5)
                if tick == 10:
                    self.ref[2] = (0.39, 0.5)
                r = self.review()
                self.assertEqual(r["missed_by_acquisition"], tick != 10)
                self.assertEqual(r["first_bad"]["time_us"], tick * 2000)
                self.assertEqual(r["unsupported_ticks"][tick % 5], 1)
                self.assertAlmostEqual(r["minimum_fraction"][tick % 5], 0.89)

    def test_single_foot_cannot_compensate(self):
        self.rows[0] = (8, 0.0, 1.1)
        self.assertTrue(self.review()["missed_by_acquisition"])

    def test_missing_and_invalid(self):
        for pos in (0, 3, -1):
            rows = self.rows.copy()
            rows.pop(pos)
            with self.assertRaises(ValueError):
                compare_window(rows, self.ref, first_tick=8, last_tick=17)
        for pair in ((False, 1), (float("nan"), 1), (1, -0.1), (1e308, 1e308)):
            self.rows[0] = (8, *pair)
            with self.assertRaises(ValueError):
                self.review()

    def test_per_foot_and_threshold_agreement(self):
        for ref in ((0.5, 0.4), (0.4, 0.499999999)):
            self.ref[2] = ref
            with self.assertRaisesRegex(ValueError, "disagrees"):
                self.review()
        del self.ref[2]
        with self.assertRaisesRegex(ValueError, "missing acquisition"):
            self.review()
