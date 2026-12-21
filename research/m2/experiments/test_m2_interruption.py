import os
from pathlib import Path
import tempfile
import unittest

from m2_interruption import replay


class InterruptionTest(unittest.TestCase):
    def test_wrong_policy(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "policy.h"
            p.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                replay(p)

    @unittest.skipUnless(os.environ.get("M2_EXIT_POLICY"), "controller source required")
    def test_evidence(self):
        rows = replay(Path(os.environ["M2_EXIT_POLICY"]))
        expected = {
            "gap": ("none", "none", "not_terminated", None, None),
            "expiry": ("expired", "none", "rejected_off", 75000, 3125000),
            "link_down": ("link", "none", "rejected_off", 70000, 3120000),
            "rising": ("expired", "unsupported", "trip", 75000, 75000),
            "no_independent_stop": ("expired", "uncommissioned", "trip", 75000, 75000),
            "disarm": ("disarm", "disarm", "trip", 70000, 70000),
            "path_lost": ("expired", "power", "trip", 75000, 75000),
            "owner_stalled": ("none", "none", "unknown", None, None),
            "commit_stalled": ("none", "none", "unknown", None, None),
            "missing_readback": ("expired", "confirmation", "trip", 75000, 3125000),
        }
        self.assertEqual(len(rows), 20)
        self.assertEqual({(r["case"], r["start_us"]) for r in rows},
                         {(k, t) for k in expected for t in (0, 2**32 - 72001)})
        for r in rows:
            case = r["case"]
            self.assertEqual(tuple(r[k] for k in ("revoked", "hard", "terminal",
                             "revoked_after_us", "terminal_after_us")), expected[case])
            self.assertEqual(r["source_age_us"], r["revoked_after_us"])
            self.assertEqual(r["physical_off"], "unknown")
            self.assertFalse(r["hardware_clearance"])
            if r["revoked_after_us"]:
                self.assertEqual(r["last_seq"], 1)
                self.assertEqual(r["revoked_stage"], "rise" if case == "rising" else "stand")
            if r["terminal"] == "unknown":
                self.assertEqual(r["last_policy_state"], "external")
                self.assertGreater(r["observed_until_us"] - r["last_call_us"], 75000)
