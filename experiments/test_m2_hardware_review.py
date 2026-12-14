import gzip
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from m2_hardware_review import IDS, PHASES, analyze, markdown, public_summary, review


def frame(n, code=0, source="A", phase=257, **changes):
    row = {
        "source": source,
        "epoch": 1,
        "ns": n * 10_000_000,
        "sample_us": n * 10_000,
        "seq": n,
        "enabled": True,
        "mask": 32767,
        "angles": [1] * 15,
        "targets": [2] * 15,
        "servo_errors": None if code is None else [code] + [0] * 14,
        "posture_status": phase,
    }
    return {**row, **changes}


class HardwareReviewTests(unittest.TestCase):
    def test_public_allowlist(self):
        axes, events, _ = analyze([frame(1), frame(2, 2)])
        events[0]["private"] = axes[0]["private"] = "REDACT"
        summary = public_summary(
            {
                "device": "REDACT",
                "groups": 1,
                "frames": 2,
                "event_history_excluded": 0,
                "axes": axes,
                "events": events,
            }
        )
        text = json.dumps(summary)
        for term in ("REDACT", '"source"', '"seq"', '"device"', '"sample_us"', '"ns"'):
            self.assertNotIn(term, text)

    def test_public_summary_against_published_observations(self):
        data = Path(__file__).resolve().parents[1] / "datasets/hardware"
        result = json.loads((data / "bit1-review-v1.json").read_text())
        health = json.loads((data / "observations-v1.json").read_text())
        context = json.loads((data / "knee-context-v1.json").read_text())
        self.assertEqual(result["groups"], len(health["runs"]))
        self.assertEqual(result["frames"], sum(r["frames"] for r in health["runs"]))
        self.assertEqual(result["event_history_excluded"], health["history"]["count"])
        self.assertEqual([a["id"] for a in result["axes"]], list(IDS))
        self.assertIsNone(result["root_cause"])
        self.assertIsNone(result["follows_physical_unit"])
        controls = result["cross_group_controls_per_onset"]
        self.assertCountEqual(
            [(e["id"], e["phase"]) for e in controls],
            [(e["motor"], e["phase"]) for e in context["events"]],
        )
        self.assertEqual(
            {
                e["id"]: (
                    e["clean_frames"],
                    e["clean_groups"],
                    e["same_known_phase_frames"],
                )
                for e in controls
            },
            {
                11: (100, 2, 50),
                13: (15, 2, None),
                21: (10, 1, None),
                24: (2497, 3, 1356),
                31: (1915, 4, None),
            },
        )
        for a, m in zip(result["axes"], health["motors"]):
            self.assertEqual(a["id"], m["id"])
            self.assertEqual(a["coded_s"], m["coded_s"])
            self.assertAlmostEqual(a["coded_s"] + a["codes_missing_s"], m["powered_s"])
            self.assertEqual(a["onsets"], m["powered_bit1"])
            self.assertEqual(a["onsets"], sum(e["id"] == a["id"] for e in controls))
            periods = a["at_risk_s_by_phase"]
            self.assertEqual(set(periods), set(PHASES))
            self.assertAlmostEqual(sum(periods.values()), a["at_risk_s"])
            self.assertEqual(
                a["per_100s"], round(a["onsets"] * 100 / a["at_risk_s"], 6)
            )

    def test_at_risk_and_mixed_bits(self):
        axes, events, _ = analyze(
            [frame(n, code) for n, code in enumerate([1, 3, 2, 0, 2])]
        )
        self.assertEqual([e["seq"] for e in events], [1, 4])
        self.assertEqual(axes[0]["coded_s"], 0.04)
        self.assertEqual(axes[0]["at_risk_s"], 0.02)
        self.assertEqual(axes[0]["per_100s"], 10000)
        self.assertEqual(axes[1]["at_risk_s"], 0.04)
        self.assertIsNone(axes[1]["phases"]["hold"]["per_100s"])

    def test_gaps_offline_and_unreported_cannot_establish_an_onset(self):
        axes, events, _ = analyze(
            [
                frame(1),
                frame(2, None),
                frame(3, 2),
                frame(4, mask=32766),
                frame(5, 2),
                frame(7, 2),
                frame(8, 2, epoch=2),
                frame(9, enabled=False),
                frame(10, 2),
                frame(11, 2, source="B"),
                frame(12, 2, source="B", sample_us=185000),
            ]
        )
        self.assertFalse(events)
        self.assertEqual(axes[0]["codes_missing_s"], 0.02)
        self.assertEqual(axes[0]["mask_missing_s"], 0.02)
        self.assertEqual(axes[0]["unresolved_high_frames"], 7)
        self.assertEqual(axes[0]["coded_s"], 0)
        self.assertEqual(axes[1]["coded_s"], 0.02)

    def test_controls_need_clean_pair_different_source_and_both_exact_angles(self):
        rows = [
            frame(1),
            frame(2),
            frame(3, 2),
            frame(4, source="B"),
            frame(5, source="B"),
            frame(6, source="B", phase=258),
            frame(7, source="B", angles=[1.001] * 15),
            frame(8, source="B", targets=[2.001] * 15),
            frame(9, source="B", mask=32766),
            frame(10, source="B"),
            frame(11, source="B", servo_errors=[0, 1] + [0] * 13),
            frame(12, source="B"),
        ]
        axes, events, _ = analyze(rows)
        self.assertEqual(axes[0]["phases"]["transition"]["at_risk_s"], 0.02)
        self.assertEqual(events[0]["clean_frames"], 2)
        self.assertEqual(events[0]["same_known_phase_frames"], 1)
        self.assertEqual(events[0]["clean_groups"], 1)

    def test_missing_phase_and_rollover(self):
        axes, events, _ = analyze(
            [
                frame(1, phase=None, seq=2**32 - 1, sample_us=2**32 - 5000),
                frame(2, 2, seq=0, sample_us=5000),
            ]
        )
        self.assertEqual(axes[0]["phases"]["unknown"]["at_risk_s"], 0.01)
        self.assertIsNone(events[0]["same_known_phase_frames"])

    def test_reject_duplicate(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            analyze([frame(1), frame(1, source="B")])

    def test_archive_cross_check(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            health = {
                "schema": "duckfoundry.health/v1",
                "device": "test",
                "motor_ids": list(IDS),
                "motors": [
                    {"id": i, "coded_s": 0.01, "powered_s": 0.01, "powered_bit1": 0}
                    for i in IDS
                ],
                "sources": [{"group": "A", "added": 2}],
                "events": [],
                "history": {"count": 7},
            }
            (folder / "telemetry.jsonl.gz").write_bytes(
                gzip.compress(
                    "\n".join(json.dumps(frame(i)) for i in range(2)).encode()
                )
            )

            def write():
                (folder / "health.json").write_text(json.dumps(health))

            write()
            result = review(folder)
            self.assertIn("7 次", markdown(result))
            self.assertIsNone(result["follows_physical_unit"])
            self.assertIsNone(result["root_cause"])
            health["motors"][0]["powered_bit1"] = 9
            write()
            with self.assertRaisesRegex(ValueError, "counts or coded exposure"):
                review(folder)
            health["sources"][0]["added"] = 3
            write()
            with self.assertRaisesRegex(ValueError, "Source counts"):
                review(folder)
            health["motor_ids"].reverse()
            write()
            with self.assertRaisesRegex(ValueError, "inventory"):
                review(folder)


if __name__ == "__main__":
    unittest.main()
