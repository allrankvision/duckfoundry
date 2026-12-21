import unittest

import m2_stand_audit as audit
import test_m2_series_evidence as fixture


def series(extra=0, reset=None, rate=0, age=None, cycle=0):
    f, w = map(list, zip(*fixture.samples()))
    a = fixture.start(fixture.HOLD, cycle)
    for stream in (f, w):
        stream[a:a] = [stream[a]] * extra
    for i in range(a, len(f)):
        offset = i * fixture.TICK_US
        sample = (offset - 25_000_000) % fixture.U32
        seq = (i - 7) % fixture.U32
        f[i] = dict(
            f[i],
            seq=seq,
            ns=(offset + fixture.TICK_US) * 1000,
            sample_us=sample,
            imu_us=sample,
        )
        w[i] = dict(w[i], seq=seq, stamp_ns=offset * 1000, observed_us=sample)
    if reset is not None:
        f[a + reset]["gyro_corrected"] = [0, 0, rate]
    if age is not None:
        f[a]["hold_elapsed_us"] = age
    return f, w


class StandAudit(unittest.TestCase):
    def check_result(self, pair, reason=None):
        r = audit.review(*pair, source=fixture.SOURCE, session=fixture.SESSION)
        self.assertEqual(r["blockers"], [] if reason is None else [reason])
        self.assertEqual(r["meets_numeric_criteria"], reason is None)
        self.assertFalse(r["hardware_clearance"] or r["real_acceptance"])
        return r

    def test_model_repeat_boundary(self):
        f, w = series()
        w = [dict(row, free_dynamics=True) for row in w]

        def check(n, completed):
            result = audit.model_prefix(f[:n], w[:n], session=fixture.SESSION, completed=completed)
            self.assertFalse(result["hardware_clearance"])
            return result
        for completed in range(1, 5):
            n = completed * fixture.LENGTH
            r = check(n, completed)
            self.assertFalse(r["veto"])
            self.assertEqual(r["blockers"], ["short_series"])
            self.assertEqual(len(r["stand_audits"]), completed)
            self.assertTrue(check(n, completed - 1)["veto"])
            self.assertTrue(check(n - 1, completed)["veto"])
        self.assertTrue(check(len(f), 5)["veto"])
        n = 4 * fixture.LENGTH
        w[15]["free_dynamics"] = False
        self.assertIn("not_free_model", check(n, 4)["blockers"])
        w[15]["free_dynamics"] = True
        f[fixture.start(fixture.HOLD, 1) + 300]["gyro_corrected"] = [0, 0, 2.1]
        self.assertIn("short_stable_window", check(n, 4)["blockers"])
        w[fixture.start(fixture.IDLE)]["left_fraction"] = 0
        self.assertIn("off_support", check(n, 4)["blockers"])

    def test_rate_limit(self):
        self.check_result(series(reset=300, rate=2))
        pair = series(reset=300, rate=2.0001, cycle=4)
        self.assertTrue(
            audit.base.review(*pair, source=fixture.SOURCE, session=fixture.SESSION)[
                "meets_numeric_criteria"
            ]
        )
        self.check_result(pair, "short_stable_window")

    def test_before_and_at_deadline(self):
        self.check_result(series(140, 123, 3, 19999))
        self.check_result(series(140, 124, 3, 0), "stand_deadline")
        self.check_result(series(140, 125, 3, 0), "stand_deadline")
        self.check_result(series(140, 123, 3))
        pair = series(140, 123, 3)
        pair[0][fixture.start(fixture.HOLD) - 1]["sample_us"] -= 1
        pair[0][fixture.start(fixture.HOLD) - 1]["imu_us"] -= 1
        pair[1][fixture.start(fixture.HOLD) - 1]["observed_us"] -= 1
        self.check_result(pair, "uncertain_hold_origin")
        self.check_result(series(140, 125, 3), "stand_deadline")

    def test_clock_and_late_reset(self):
        self.check_result(series(140, 130, 3), "stand_deadline")
        self.check_result(series(140, 620, 3), "short_stable_window")
        self.check_result(series(age=20000), "hold_origin")
        self.check_result(series(age=True), "hold_origin")

    def test_original_veto_is_preserved(self):
        f, w = series()
        w[fixture.start(fixture.HOLD)]["fallen"] = True
        self.check_result((f, w), "intervention_or_fall")

    def test_independent_load_clock(self):
        for lag in (0, 1):
            f, w = series(140, 123, 3, 19999)
            device = [
                dict(x, source="device", autonomous=True, supervised=False) for x in f
            ]
            obs = [fixture.device_witness(x, i) for i, x in enumerate(w)]
            obs[fixture.start(fixture.HOLD) + 624]["load_observed_us"] -= lag
            r = audit.review(device, obs, source="device", session=fixture.SESSION)
            self.assertEqual(r["blockers"], ["stand_deadline"] if lag else [])
            self.assertFalse(r["hardware_clearance"] or r["real_acceptance"])

    def test_reused_imu_on_first_eligible_tick(self):
        f, w = series(140, 123, 3, 19999)
        i = fixture.start(fixture.HOLD) + 624
        f[i]["imu_us"] = f[i - 1]["imu_us"]
        self.check_result((f, w), "short_stand")

    def test_reacquired_window_must_still_meet_original_deadline(self):
        for at, reason in [(123, None), (124, "stand_deadline")]:
            f, w = series(140, age=0)
            i = fixture.start(fixture.HOLD) + at
            f[i]["imu_us"] = f[i - 1]["imu_us"]
            result = self.check_result((f, w), reason)
            self.assertTrue(result["generic_numeric_criteria"])
            row = result["stand_audits"][0]
            self.assertEqual(row["last_reused_seq"], f[i]["seq"])
            self.assertEqual(row["qualification_us"], [(at + 501) * fixture.TICK_US] * 2)

    def test_equal_durations_are_not_common_coverage(self):
        f, w = series()
        device = [dict(x, source="device", autonomous=True, supervised=False) for x in f]
        obs = [fixture.device_witness(x, i) for i, x in enumerate(w)]
        for phase, count, key, prefix, reason in (
            (fixture.HOLD, 501, "stand_us", "load_", "short_stable_window"),
            (fixture.SEAT, 151, "seat_us", "", "short_seat_overlap"),
            (fixture.RESTORE, 151, "off_us", "load_", "short_off_overlap"),
        ):
            with self.subTest(phase=phase):
                rows = obs.copy()
                start = fixture.start(phase)
                us, ns = prefix + "observed_us", prefix + "stamp_ns"
                for i in range(start, start + count):
                    rows[i] = dict(obs[i], **{
                        us: (obs[i][us] - 5000) % fixture.U32,
                        ns: obs[i][ns] - 5_000_000,
                    })
                r = audit.review(device, rows, source="device", session=fixture.SESSION)
                self.assertTrue(r["generic_numeric_criteria"])
                self.assertFalse(r["meets_numeric_criteria"])
                self.assertEqual(r["blockers"], [reason])
                c = r["cycles"][0]
                self.assertEqual(c[key], (count - 1) * fixture.TICK_US)
                self.assertEqual(c["common_dwell_us"][key], c[key] - 5000)
                self.assertFalse(r["hardware_clearance"] or r["real_acceptance"])

    def test_common_clock_wrap_and_submicrosecond_edges(self):
        # Same host time base, with receipt 20 ms after sampled time.
        def clock(t, pose=0, load=0):
            us = (t - 1) % fixture.U32
            ns = t * 1000 + 10_000_000
            return us, us, ns + 20_000_000, us, ns + pose, us, ns + load, ns

        span = audit.base._common_dwell
        self.assertEqual(span(clock(0), clock(3_000_000)), 3_000_000)
        self.assertEqual(span(clock(0, 1), clock(3_000_000, 1)), 2_999_999)
        self.assertEqual(span(clock(0, 1, -1), clock(3_000_001, 1, -1)), 3_000_000)
        self.assertEqual(span(clock(0, 1, -1), clock(0, 1, -1)), 0)

    def test_overlap_can_recover_before_cutoff(self):
        for extra, expected in ((0, ["short_stable_window"]), (1, [])):
            f, w = series(extra)
            device = [dict(x, source="device", autonomous=True, supervised=False) for x in f]
            obs = [fixture.device_witness(x, i) for i, x in enumerate(w)]
            for i in range(fixture.start(fixture.HOLD), fixture.start(fixture.DESCEND) + extra):
                device[i]["imu_us"] = (device[i]["imu_us"] - 1) % fixture.U32
            r = audit.review(device, obs, source="device", session=fixture.SESSION)
            self.assertEqual(r["blockers"], expected)
            self.assertEqual(r["meets_numeric_criteria"], bool(extra))

    def test_transport_must_not_collapse_mapped_samples(self):
        f, w = series()
        device = [dict(x, source="device", autonomous=True, supervised=False) for x in f]
        obs = [fixture.device_witness(x, i) for i, x in enumerate(w)]
        # Both acquisition times would map to the same point of the first
        # video interval, even though all native sensor counters advance.
        device[1]["transport_us"] += fixture.TICK_US
        obs[1].update(stamp_ns=5_000_000, load_stamp_ns=5_000_000)
        r = audit.review(device, obs, source="device", session=fixture.SESSION)
        self.assertEqual(r["blockers"], ["sample_mapping_gap"])
        self.assertEqual(r["first_failure_index"], 1)
