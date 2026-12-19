import json
from pathlib import Path
import struct
import unittest

from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from m2_live_health import IDS, collect, review, voltage_series

FIXTURES = Path(__file__).parent / "fixtures/m2-encoder"


def survey(seq, low=None, alarm=False):
    raw = bytearray(184)
    struct.pack_into("<6I2H", raw, 0, seq, seq, 0, int(alarm), 0, 0, 32767, 0)
    struct.pack_into("<H", raw, 182, 2)
    raw[88:103] = bytes([29]*15)
    raw[103:118] = bytes([75]*15)
    if low is not None:
        raw[103+IDS.index(low)] = 74
    return dict(off_snapshot=True, packet=raw.hex())


def window(seq):
    rows = [dict(kind="feedback", epoch=2, seq=i, sample_us=i*10000, imu_us=i,
                 command_seq=1, angles=[0]*15, mask=32767, enabled=False,
                 imu_ok=True, watchdog=False, servo_errors=[0]*15)
            for i in range(seq-43,seq+1)]
    raw = dict(mcu_seq=seq, bench_imu_us=seq, motors=list(IDS), angles=[0]*15,
               mcu_command_seq=1, enabled=False, arming=False, mode="shadow",
               servo_alarms={}, mcu_watchdog=False, imu_ok=True, feedback_age_ms=1,
               raw_mask=32767, sequence_gaps=0, bad_frames=0, mcu_report_drops=0,
               mcu_overruns=0, loop_missed=0, mcu_servo_debug=False, mcu_calibrating=False)
    return dict(raw=raw,setup=dict(session="test",events=rows,motor_ids=list(IDS)))


def evidence(n=100):
    return dict(start=window(n+1), end=window(n+105), first=survey(n),
                last=survey(n+100), elapsed_s=1,
                boot=json.loads((FIXTURES/"boot.json").read_text()))


class LiveHealth(unittest.TestCase):
    def test_seated_ankle_series(self):
        data = json.loads((FIXTURES/"ankle-review.json").read_text())
        self.assertFalse(data["stand_clearance"])
        self.assertIsNone(data["root_cause"])
        self.assertEqual(data["foot_support"], "unknown")
        self.assertEqual(len(data["attempts"]), 7)
        for session, item in enumerate(data["attempts"], 1):
            self.assertEqual(item["alarm_delta"], 0)
            if item["trace"] is None:
                self.assertIn(item["result"], ("timing_overrun", "start_rejected"))
                continue
            e = evidence()
            trace = dict(item["trace"], session=session)
            e["first"]["ankle_diagnostic"] = e["last"]["ankle_diagnostic"] = trace
            if item["result"] == "incomplete_read":
                self.assertIn("probe_fault", review(e)["blockers"])
                self.assertEqual(item["incomplete_delta"], 1)
            else:
                self.assertEqual(review(e)["blockers"], [])
                self.assertTrue(item["stop_readback"])
                self.assertEqual(item["overrun_delta"] + item["incomplete_delta"], 0)

    def test_isolated_fault_persists_after_current_feedback_recovers(self):
        item = evidence()
        trace = dict(session=1, id=24, phase=6, on=1, off=1, fault=1, reason=0,
                     samples=4, elapsed_us=45546, target_ticks=0, end_target_ticks=0)
        item["first"]["ankle_diagnostic"] = trace
        self.assertIn("probe_changed_or_missing", review(item)["blockers"])
        item["last"]["ankle_diagnostic"] = trace
        self.assertIn("probe_fault", review(item)["blockers"])
        trace.update(fault=0)
        self.assertIn("probe_incomplete_return", review(item)["blockers"])
        trace.update(target_ticks=8, elapsed_us=160000, samples=16)
        self.assertEqual(review(item)["blockers"], [])
        trace.update(off=0)
        self.assertIn("probe_unconfirmed", review(item)["blockers"])
        trace.update(off=None)
        self.assertIn("probe_invalid", review(item)["blockers"])

    def test_global_off_does_not_prove_single_servo_off(self):
        for name in ("mcu_servo_debug", "mcu_calibrating"):
            for side in ("start","end"):
                e = evidence()
                e[side]["raw"][name] = True
                self.assertIn("exclusive_mode_or_unknown", review(e)["blockers"])
                del e[side]["raw"][name]
                self.assertIn("exclusive_mode_or_unknown", review(e)["blockers"])

    def test_fresh(self):
        self.assertEqual(review(evidence())["blockers"], [])

    def test_alarm_preserved_when_window_unavailable(self):
        first = survey(100, alarm=True)
        with TemporaryDirectory() as td, patch("m2_live_health.build_opener") as client:
            path = Path(td)/"survey.json"
            client.return_value.open.side_effect = [BytesIO(json.dumps(first).encode()), OSError()]
            result = collect("http://localhost", path)
            self.assertEqual(result["blockers"], ["latched_alarm","survey_unavailable"])
            self.assertEqual(json.loads(path.read_text())["first"], first)

    def test_old_packet(self):
        for seq in (100, 101, 130, 206):
            self.assertIn("stale_snapshot", review(dict(evidence(),last=survey(seq)))["blockers"])

    def test_earlier_voltage_and_latched_fault(self):
        result = review(dict(evidence(),first=survey(100,23),last=survey(200,alarm=True)))
        self.assertEqual(result["min_decivolts"],74)
        self.assertEqual(result["blockers"],["latched_alarm","voltage_23"])

    def test_restart_or_gap(self):
        e = evidence()
        e["end"]["setup"]["session"] = "another"
        e["end"]["raw"]["sequence_gaps"] = 1
        self.assertEqual(review(e)["blockers"],["sequence_gaps","session_changed"])

    def test_missing_alarm_data(self):
        e = evidence()
        e["end"]["setup"]["events"][1]["servo_errors"] = None
        self.assertIn("invalid_feedback",review(e)["blockers"])

    def test_overlap(self):
        self.assertEqual(voltage_series([evidence(),evidence(200)])["seq_offset"],[0,100,200])
        with self.assertRaises(ValueError):
            voltage_series([evidence(),evidence(300)])
        with self.assertRaises(ValueError):
            voltage_series([evidence(),dict(evidence(200),first=survey(200,23))])

    def test_redacted_measurement(self):
        series = json.loads((FIXTURES/"off-voltage.json").read_text())
        self.assertEqual(series["seq_offset"], list(range(0,1300,100)))
        self.assertEqual(series["motor_ids"],list(IDS))
        self.assertEqual(len(series["decivolts"]),13)
        self.assertTrue(all(len(r)==15 for r in series["decivolts"]))
        columns = zip(*series["decivolts"])
        counts = {m:sum(x < 75 for x in col) for m,col in zip(IDS,columns)}
        self.assertEqual({m:n for m,n in counts.items() if n}, {23:5,33:1})
