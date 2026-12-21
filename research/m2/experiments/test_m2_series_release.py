"""Synthetic five-round streams and independent-format release waveforms."""
import hashlib
import json
import unittest

import m2_series_release as gate
import test_m2_series_evidence as series
from test_m2_off_wire import IDS, sample, add, packet
from test_m2_stop_join import signals, inputs, OFF

FIRST = series.U32 - 25_000_000
ARGS = dict(session=series.SESSION, build="a"*64, first_us=FIRST, synthetic=True)


def capture(i, seq, origin, fall, *, bad=None, duplicate=False, late=False, stuck=False):
    r = sample()
    r.update(window_seq=seq, epoch=0, capture=f"episode-{i}", stop_us=3_070_000)
    add(r, "tx", packet(254, 4, 3, 40, 0))
    for sid in IDS:
        add(r, "tx", packet(sid, 4, 2, 40, 1))
        add(r, "rx", packet(sid, 3, 0, int(sid == bad)),
            at=19926 if late and sid == 34 else None)
    events = signals(r) | signals(r, "rx")
    events[9000] = {key: value for key, value in OFF.items() if key != "output_34"}
    if not stuck:
        events[fall] = {"output_34": "0"}
    events[7000 + (0 if duplicate else i)] = {"progress": "1"}
    _, edges, meta, manifest = inputs(r, events, rx=True)
    for row in [r, *r["bytes"]]:
        row["start_us"] += origin
        row["stop_us"] += origin
    uart = json.dumps(r).encode()
    manifest.update(session=series.SESSION, build_sha256=ARGS["build"],
                    trigger_wire_us=origin, wire_sha256=hashlib.sha256(uart).hexdigest())
    return uart, edges, meta, manifest


def make(extra=1, change=None, first=FIRST, **kwargs):
    f, w, archives = [], [], []
    for j, (row, obs) in enumerate(series.samples()):
        i = j // series.LENGTH
        for _ in range(1 + (extra if j % series.LENGTH == series.LENGTH-1 else 0)):
            n = len(f)
            seq = (n-7) % series.U32
            stamp = first + n*series.TICK_US
            tick = stamp % series.U32
            if j == series.start(series.RESTORE, i):
                archives.append(capture(i, seq, stamp, 19995 if i != change else 19996, **kwargs))
            f.append(dict(row, source="device", supervised=False, autonomous=True,
                          build_sha256=ARGS["build"], sample_us=tick, imu_us=tick,
                          seq=seq, ns=(n+1)*series.TICK_US*1000))
            w.append(series.device_witness(dict(obs, seq=seq, observed_us=tick,
                                               stamp_ns=n*series.TICK_US*1000), n))
    return f, w, archives


class Release(unittest.TestCase):
    def audit(self, data, **kw):
        result = gate.review(*data, **(ARGS | kw))
        self.assertFalse(result["hardware_clearance"] or result["real_acceptance"]
                         or result["physical_release_verified"] or result["source_authenticated"])
        return result

    def test_common_window(self):
        result = self.audit(make())
        self.assertTrue(result["timing_compatible"], result["blockers"])
        self.assertEqual([r["common_us"] for r in result["releases"]], [3000000]*5)
        short = self.audit(make(extra=0))
        self.assertTrue(short["series"]["meets_numeric_criteria"])
        self.assertEqual(short["blockers"].count("short_release_overlap"), 5)
        self.assertEqual(short["blockers"].count("restart_not_separated"), 4)
        for i in range(5):
            late = self.audit(make(change=i))
            self.assertEqual(late["blockers"], ["short_release_overlap"])
            self.assertEqual(late["releases"][i]["common_us"], 2980000)

    def test_last_axis_and_wrap(self):
        first = series.U32 - series.start(series.RESTORE)*series.TICK_US - 15000
        self.assertTrue(self.audit(make(first=first), first_us=first)["timing_compatible"])
        self.assertIn("unresolved_outputs", self.audit(make(stuck=True))["blockers"])
        late = self.audit(make(late=True))
        self.assertEqual(late["blockers"], ["short_release_overlap"]*5)
        self.assertEqual(late["releases"][0]["earliest_credit_us"], 20001)

    def test_evidence(self):
        data = make()
        self.assertIn("source", self.audit(data, synthetic=False)["blockers"])
        self.assertIn("origin", self.audit(data, first_us=0)["blockers"])
        self.assertIn("release_binding", self.audit(data, first_us=FIRST+series.U32)["blockers"])
        self.assertIn("reused_capture", self.audit(make(duplicate=True))["blockers"])
        self.assertIn("unresolved_reply", self.audit(make(bad=34))["blockers"])
        f, w, episodes = data
        self.assertIn("release_count", self.audit((f, w, episodes[:-1]))["blockers"])
        self.assertIn("release_binding", self.audit((f, w, episodes[::-1]))["blockers"])
        f[-1]["build_sha256"] = "b"*64
        self.assertIn("build", self.audit(data)["blockers"])
        f[0]["watchdog"] = True
        self.assertIn("feedback", self.audit(data)["blockers"])

    def test_cross_round_bounds(self):
        for gap, reason in [(6, None), (5, "restart_not_separated"),
                            (0, "restart_not_separated"), (-100, "restart_not_separated")]:
            r = gate._boundary(12345, 5, 12345+gap, 30000, 3)
            self.assertEqual(r["blocker"], reason)
        for gap, reason in [(-9, "contradictory_output_windows"),
                            (-8, "uncertain_output_order"), (0, "uncertain_output_order"),
                            (8, "uncertain_output_order"), (9, "restart_not_separated")]:
            r = gate._boundary(30000, 5, 12000, 30000+gap, 3)
            self.assertEqual(r["blocker"], reason)

    def test_external_record_outlasts_serial(self):
        first = series.U32 - series.start(series.RESTORE)*series.TICK_US - 500000
        f, w, episodes = make(first=first)
        for i in range(4):
            uart, raw, meta, manifest = episodes[i]
            span = episodes[i+1][3]["trigger_wire_us"] - manifest["trigger_wire_us"]
            updated = json.loads(meta)
            end = manifest["trigger_observer_us"] + span + 50000
            raw = raw.replace(f',{updated["end_us"]},'.encode(), f',{end},'.encode())
            updated.update(end_us=end, sha256=hashlib.sha256(raw).hexdigest())
            meta = json.dumps(updated).encode()
            manifest = dict(manifest, metadata_sha256=hashlib.sha256(meta).hexdigest(),
                            edges_sha256=updated["sha256"])
            changed = episodes.copy()
            changed[i] = uart, raw, meta, manifest
            self.assertNotIn("invalid", gate.join.review(*changed[i]))
            result = self.audit((f, w, changed), first_us=first)
            self.assertEqual(result["blockers"], ["contradictory_output_windows"])
            self.assertEqual(result["boundaries"][i]["trigger_minus_tail_us"], [-50010, -49990])
            self.assertFalse(result["timing_compatible"])
