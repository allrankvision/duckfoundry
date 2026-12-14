from unittest import TestCase

from m2_settings_review import review_settings
from test_m2_boot_settings import fragments


class Review(TestCase):
    def setUp(self):
        self.parts = fragments()

    def envelope(self, *, sign=True):
        if sign:
            state = 2166136261
            for part in self.parts:
                for b in part[16:]:
                    state = (state ^ b) * 16777619 & 0xFFFFFFFF
            for part in self.parts:
                part[8:12] = state.to_bytes(4, "little")
        return {
            "boot_only": True,
            "simultaneous": False,
            "complete_transport": True,
            "hardware_clearance": False,
            "packets": [p.hex() for p in self.parts],
        }

    def test_clean_with_difference_and_echo(self):
        self.parts[2][26] |= 128
        self.parts[1][32] = 0
        r = review_settings(self.envelope(), 120)
        self.assertFalse(r["blockers"] or r["hardware_clearance"])
        self.assertEqual(r["observed_splits"]["16"]["0"], [11])
        self.assertEqual(r["findings"]["12"], [[16, ["possible_echo"]]])
        self.assertEqual(r["valid_windows"], 300)

    def test_missing_invalid_and_error_coexist(self):
        self.parts[0][28] = 2
        e = self.envelope()
        e["packets"][1:3] = [None, "ff"]
        r = review_settings(e, 120)
        for reason in ("error_header", "pending", "invalid", "unknown", "incomplete"):
            self.assertIn("settings_" + reason, r["blockers"])

    def test_digest_and_identity(self):
        self.parts[2][32] = 0
        self.assertIn(
            "settings_incomplete",
            review_settings(self.envelope(sign=False), 120)["blockers"],
        )
        self.parts.reverse()
        self.assertIn(
            "settings_invalid", review_settings(self.envelope(), 120)["blockers"]
        )

    def test_transport_is_not_a_good_read(self):
        self.parts[-1][-4] = 1
        result = review_settings(self.envelope(), 120)
        self.assertIn("settings_off_unconfirmed", result["blockers"])
        self.assertEqual(result["valid_windows"], 280)

    def test_stale_future_repeat_and_wrap(self):
        for ref in (113, 901):
            self.assertIn(
                "settings_stale", review_settings(self.envelope(), ref)["blockers"]
            )
        for i, p in enumerate(self.parts):
            p[4:8] = ((i - 7) & 0xFFFFFFFF).to_bytes(4, "little")
        self.assertFalse(review_settings(self.envelope(), 12)["blockers"])
        self.parts[1][4:8] = self.parts[0][4:8]
        self.assertIn(
            "settings_duplicate_seq", review_settings(self.envelope(), 12)["blockers"]
        )

    def test_metadata_must_be_explicit(self):
        for e in (
            None,
            {},
            dict(self.envelope(), hardware_clearance=0),
            dict(self.envelope(), complete_transport=1),
        ):
            self.assertIn("settings_envelope", review_settings(e, 120)["blockers"])
        with self.assertRaises(ValueError):
            review_settings(self.envelope(), True)
