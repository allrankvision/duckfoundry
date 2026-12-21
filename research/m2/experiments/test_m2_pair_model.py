"""Cross-check the model, exact timestamps and support observer on local captures."""

import csv
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "runs/m2-pair-exit-20261221"


def records(name):
    return [
        json.loads(line) for line in (ROOT / f"{name}.jsonl").read_text().splitlines()
    ]


@unittest.skipUnless(
    (ROOT / "support.jsonl").exists(), "requires local simulation records"
)
class ModelExit(unittest.TestCase):
    def test_timing_and_task_credit(self):
        with (ROOT / "gate.csv").open() as f:
            exact = {r["path"]: r for r in csv.DictReader(f) if r["mode"] == "poll"}
        self.assertEqual(len(exact), 88)
        for group, size in (("all", 88), ("sensitivity", 52), ("support", 112)):
            rows = records(group)
            self.assertEqual(len(rows), size)
            if group == "all":
                self.assertEqual({row["path"] for row in rows}, set(exact))
            for row in rows:
                window = exact[row["path"]]
                self.assertFalse(row["hardware_clearance"])
                self.assertEqual(row["ticks"], 64)
                self.assertEqual(row["trip"], int(window["trip"]))
                if row["trip"]:
                    self.assertEqual(row["later"], int(window["later"]))
                    self.assertEqual(
                        (row["joins"], row["completed"], row["cause"]), (1, 0, 3)
                    )
                    self.assertTrue(row["rejected"])
                    self.assertFalse(row["single_model_pass"])
                else:
                    self.assertEqual((row["joins"], row["completed"]), (0, 1))

    def test_alarm_revoke_and_motion_separate(self):
        rows = records("sensitivity")
        for poll, timer in zip(rows[4::2], rows[5::2], strict=True):
            self.assertFalse(poll.pop("timer"))
            self.assertTrue(timer.pop("timer"))
            self.assertEqual(timer["age"], 75000)
            self.assertEqual(
                poll.pop("at") - timer.pop("at"), poll.pop("age") - timer.pop("age")
            )
            self.assertEqual(poll, timer)
        self.assertEqual(sum(r["supported"] for r in rows[4:]), 12)

    def test_release_counterexamples(self):
        rows = records("support")
        for i in range(0, len(rows), 4):
            for j in (i, i + 2):
                a, b = rows[j : j + 2]
                x, y = a["fine"], b["fine"]
                self.assertEqual((x["peak"], y["peak"]), (12, 0))
                self.assertEqual(x["state"], y["state"])
                self.assertEqual(x["before"], y["before"])
                self.assertEqual(x["before"]["points"], 1500)
                self.assertFalse(b["supported"])
                if a["fixed"]:
                    self.assertTrue(a["supported"])
                    self.assertEqual(x["before"]["below"], 0)
                    self.assertEqual(y["after"]["first"][0], 102000)
                elif not a["supported"]:
                    self.assertLess(x["seated"]["first"][0], 0)
