from unittest import TestCase

from m2_boot_settings import REGS
from m2_inherited_profile import compare_boot_bytes
from test_m2_boot_settings import fragments


def snapshot(changes=(), echo=False):
    parts = fragments()
    profile = bytes(
        [0, 232, 3, 52, 1, 4, 200, 5, 10, 52, 1, 0, 0, 232, 3, 5, 10, 0, 0, 0]
    )
    for i, p in enumerate(parts):
        p[22::10] = profile
        p[22 + 10 * REGS.index(69)] = i
        p[22 + 10 * REGS.index(70)] = 255 - i
    if echo:
        parts[0][26] |= 128
    for i, addr, value in changes:
        parts[i][22 + 10 * REGS.index(addr)] = value
    state = 2166136261
    for part in parts:
        for b in part[16:]:
            state = (state ^ b) * 16777619 & 0xFFFFFFFF
    for part in parts:
        part[8:12] = state.to_bytes(4, "little")
    return {
        "boot_only": True,
        "simultaneous": False,
        "complete_transport": True,
        "hardware_clearance": False,
        "packets": [x.hex() for x in parts],
    }


class InheritedSettings(TestCase):
    def test_current_readings_do_not_authorize_or_reject(self):
        r = compare_boot_bytes(snapshot(), 120)
        self.assertTrue(r["matches_reference"])
        self.assertFalse(
            r["current_state_known"]
            or r["atomic_words"]
            or r["hardware_clearance"]
            or r["real_acceptance"]
        )
        self.assertIsNone(r["alarm_root_cause"])

    def test_both_ankles(self):
        r = compare_boot_bytes(
            snapshot((i, a, 0) for i in (4, 9) for a in (44, 45)), 120
        )
        self.assertFalse(r["matches_reference"])
        self.assertEqual(
            [(x["axis"], x["address"]) for x in r["differences"]],
            [(14, 44), (14, 45), (24, 44), (24, 45)],
        )

    def test_equal_but_wrong_still_differs(self):
        r = compare_boot_bytes(
            snapshot((i, a, 0) for i in range(15) for a in (28, 29, 44, 45)), 120
        )
        self.assertEqual(len(r["differences"]), 60)
        self.assertFalse(r["matches_reference"])

    def test_each_setting_including_jaw_is_compared(self):
        for addr in (16, 17, 21, 22, 28, 29, 33, 38, 44, 45, 46, 47, 48, 49, 50, 51):
            with self.subTest(addr=addr):
                r = compare_boot_bytes(snapshot([(14, addr, 255)]), 120)
                self.assertEqual(len(r["differences"]), 1)
                self.assertEqual(r["differences"][0]["axis"], 34)

    def test_uncertain_observation_never_gets_a_profile_result(self):
        invalid = snapshot()
        invalid["packets"][0] = None
        for s, t in (
            (snapshot(echo=True), 120),
            (invalid, 120),
            (snapshot(), 1000),
            (snapshot([(0, 40, 1)]), 120),
        ):
            with self.assertRaises(ValueError):
                compare_boot_bytes(s, t)
