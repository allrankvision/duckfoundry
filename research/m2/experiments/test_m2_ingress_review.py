"""Synthetic handoff records only. No bridge, helper binaries or archived runs."""

import hashlib
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import m2_stream_review as review
else:
    import m2_stream_review as review

ingress = review.ingress


def trial(case="baseline", fast=False):
    data = {
        "case": case,
        "flush_main": fast,
        "stall_ms": 0 if case == "baseline" else 1,
        "ingress": True,
        "incident": True,
        "queue_trace": True,
        "shadow_load": True,
        "method": "duck_state",
        "rate": 2000000,
        "trigger_seq": 3032,
        "status": "complete",
        "trace_ok": True,
        "pacer_exit": 0,
    }
    # Encoded offsets include an initial zero, a 19-byte handshake and
    # 266+16 bytes of DATA. Two writes and two reads split at different
    # offsets. The first read returns before the writing syscall returns.
    raw = [
        f"ingress,{int(fast)},{int(case == 'postmain')},{int(case == 'prewrite')},1000",
        "txpoll,0,20,10,12,10000,12000",
        "txwrite,0,20,13000,14000",
        "enqueued,3032,1000",
    ]
    if case == "postmain" and not fast:
        raw.append("postmain,1000000,2000000")
    raw.append("txpoll,20,282,2000,2005,2000000,2005000")
    if case == "prewrite":
        raw.append("prewrite,2005000,3005000")
    raw += ["txwrite,20,150,3005000,4100000", "txwrite,170,132,4110000,4120000"]
    if case == "postmain" and fast:
        raw.append("postmain,4120000,5120000")
    lines = [
        "ingress,0,20,5000,13000,14000,16000,100",
        "delimiter,0",
        "slice,1,19",
        "wire,to_go,100,100,101,102,4,0,0,4,9",
        "wire,to_cpp,101,101,102,103,1,0,0,4,1",
    ]
    if case == "preread":
        lines.append("preread,3006000,4006000")
    lines += [
        "ingress,20,100,2000000,3006000,4006000,4010000,4000000",
        "ingress,120,182,4010000,4110000,4115000,4130000,4120000",
        "slice,20,266",
        "wire,to_go,4000000,4120000,4180000,5380000,1,0,1,4,256",
        "slice,286,16",
        "wire,to_go,4120000,4120000,5381000,5480000,1,1,1,4,6",
        "wire,to_cpp,5500000,5500000,5501000,5502000,2,0,2,4,0",
    ]
    a = review.Attempt(990, 3032, 0, 1, 1024, 0, 0, 4, 0, 0, 0, 0, 0, 262, 1000)
    return data, raw, lines, {(3032, 0): [a]}


def check(data, raw, lines, groups):
    segments, confirmed = review.pair_frames(lines)
    if len(confirmed) != len(segments):
        raise ValueError("unconfirmed synthetic segments")
    return ingress.check(data, "\n".join(raw).encode(), lines, groups, segments)


class HandoffTests(unittest.TestCase):
    def test_compensating_slice_edits_move_the_wait(self):
        # One poll, two writes 80 ms apart, a coalesced read. Moving
        # the first DATA boundary back a byte would attribute the delay
        # to recv instead of the wait for the second write.
        data, _, _, groups = trial()
        groups[3032, 0][0] = groups[3032, 0][0]._replace(queued=1, room=768)
        raw = [
            "ingress,0,0,0,1000",
            "enqueued,3032,1000",
            "txpoll,0,295,1001,1005,1001000,1005000",
            "txwrite,0,13,1050000,1060000",
            "txwrite,13,282,81060000,81070000",
        ]
        lines = [
            "wire,to_cpp,100,100,50000,100000,1,0,0,4,1",
            "ingress,0,295,1030000,81080000,81100000,81200000,81200000",
            "slice,0,13",
            "wire,to_go,81200000,81200000,81410000,81420000,1,0,1,4,3",
            "slice,13,266",
            "wire,to_go,81200000,81200000,81410000,82700000,1,1,1,4,256",
            "slice,279,16",
            "wire,to_go,81200000,81200000,82710000,82800000,1,2,1,4,6",
            "wire,to_cpp,82900000,82900000,83000000,83010000,2,0,3,4,0",
        ]
        point, _ = check(data, raw, lines, groups)
        self.assertEqual(point["write_wait_us"], 80055)
        self.assertEqual(point["to_recv_min_us"], 130)
        lines[2], lines[4] = "slice,0,12", "slice,12,267"
        with self.assertRaisesRegex(ValueError, "encoded frame length"):
            check(data, raw, lines, groups)

    def test_handshake_length_and_arrival(self):
        for bad in ("length", "arrival"):
            t = trial()
            lines = t[2]
            if bad == "length":
                lines[2] = "slice,1,18"
                lines[3:4] = [lines[3], "delimiter,19"]
            else:
                lines[3] = lines[3].replace("100,100", "99,100")
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check(*t)

    def test_cobs_nonterminal_block_boundary(self):
        # At exactly 254 raw bytes a terminal full block does not add
        # another code. With one more byte either length can occur.
        for size, encoded, valid in (
            (246, 256, True),
            (246, 257, False),
            (247, 257, True),
            (247, 258, True),
            (247, 259, False),
            (256, 267, True),
            (256, 268, False),
        ):
            writes = ingress.Ranges([ingress.Span(0, encoded, 1, 2)])
            lines = [
                f"ingress,0,{encoded},1,2,3,4,5",
                f"slice,0,{encoded}",
                f"wire,to_go,5,5,6,7,1,0,0,4,{size}",
            ]
            frame = review.Frame(5, 5, 6, 7, 1, 0, 0, 4, size)
            with self.subTest(size=size, encoded=encoded):
                if valid:
                    ingress.pacer(lines, writes, [frame])
                else:
                    with self.assertRaisesRegex(ValueError, "encoded frame length"):
                        ingress.pacer(lines, writes, [frame])

    def test_split_and_overlapping_write(self):
        point, points = check(*trial())
        self.assertEqual(points, [point])
        self.assertEqual(point["seq"], 3032)
        self.assertEqual(point["to_recv_min_us"], 0)
        self.assertEqual(point["to_recv_max_us"], 1005)
        self.assertEqual(point["poll_wait_us"], 1000)
        self.assertEqual(point["poll_us"], 5)
        self.assertEqual(point["write_wait_us"], 1000)
        self.assertEqual(point["until_last_input_us"], 2130)
        self.assertEqual(point["wake_to_recv_us"], 1000)

    def test_closed_boundaries_and_short_pause(self):
        for case, fast in (
            ("postmain", False),
            ("postmain", True),
            ("preread", False),
            ("prewrite", True),
        ):
            with self.subTest(case=case, fast=fast):
                t = trial(case, fast)
                check(*t)
                rows = t[2] if case == "preread" else t[1]
                i = next(i for i, r in enumerate(rows) if r.startswith(case + ","))
                name, start, end = rows[i].split(",")
                rows[i] = f"{name},{start},{int(end) - 1}"
                with self.assertRaises(ValueError):
                    check(*t)
                # Full duration, shifted just outside the relevant operation.
                shift = -1 if fast or case == "preread" else 1
                rows[i] = f"{name},{int(start) + shift},{int(end) + shift}"
                with self.assertRaises(ValueError):
                    check(*t)

    def test_duplicate_or_missing_records(self):
        for case, side, name in (
            ("baseline", 1, "ingress"),
            ("baseline", 1, "enqueued"),
            ("baseline", 1, "txpoll"),
            ("baseline", 1, "txwrite"),
            ("baseline", 2, "delimiter"),
            ("baseline", 2, "slice"),
            ("baseline", 2, "ingress"),
            ("baseline", 2, "wire,to_go"),
            ("preread", 2, "preread"),
            ("postmain", 1, "postmain"),
            ("prewrite", 1, "prewrite"),
        ):
            for count in (0, 2):
                with self.subTest(case=case, name=name, count=count):
                    t = trial(case)
                    rows = t[side]
                    i = next(i for i, r in enumerate(rows) if r.startswith(name + ","))
                    rows[i : i + 1] = [rows[i]] * count
                    with self.assertRaises(ValueError):
                        check(*t)

    def test_bad_byte_or_frame_identity(self):
        for source, old, new in [
            (1, "txwrite,170", "txwrite,171"),
            (1, "txpoll,20,282", "txpoll,20,281"),
            (1, "enqueued,3032,1000", "enqueued,3032,999"),
            (1, "enqueued,3032,1000", "enqueued,3032,2001"),
            (1, "enqueued,3032", "enqueued,3033"),
            (1, "txwrite,170,132,4110000,4120000", "txwrite,170,132,4130001,4130002"),
            (2, "delimiter,0", "delimiter,1"),
            (2, "slice,20,266", "slice,20,265"),
            (2, "slice,286,16", "slice,286,17"),
            (2, "ingress,120,182", "ingress,121,182"),
            (2, "4115000,4130000,4120000", "4115000,4130000,4120001"),
            (2, "4010000,4110000", "4009999,4110000"),
            (2, "5380000,1,0,1", "5380000,1,1,1"),
            (2, "5480000,1,1,1", "5480000,1,0,1"),
            (2, "1,1,1,4,6", "1,1,1,4,7"),
        ]:
            with self.subTest(old=old, new=new):
                t = trial()
                self.assertIn(old, "\n".join(t[source]))
                t[source][:] = [r.replace(old, new) for r in t[source]]
                with self.assertRaises(ValueError):
                    check(*t)

    def test_non_monotonic_outside_active_window(self):
        for extra in ("enqueued,1,1200", "enqueued,183350,999"):
            t = trial()
            t[1].append(extra)
            with self.assertRaisesRegex(ValueError, "non-monotonic"):
                check(*t)

    def test_trigger_requires_successful_target(self):
        for fields in (
            {"reason": 3},
            {"queued": 1},
            {"acknowledged": 1},
            {"size": 255},
        ):
            with self.subTest(fields=fields):
                t = trial()
                g = t[-1][3032, 0]
                g[0] = g[0]._replace(**fields)
                with self.assertRaises(ValueError):
                    check(*t)

    def test_frame_identity_not_just_size(self):
        data, raw, lines, groups = trial()
        frames, _ = review.pair_frames(lines)
        frames[0] = frames[0]._replace(seq=1)
        with self.assertRaises(ValueError):
            ingress.check(data, "\n".join(raw).encode(), lines, groups, frames)

    def test_missing_and_disagreeing_peer_metadata(self):
        for mode in (None, 1, True):
            t = trial()
            if mode is None:
                del t[0]["flush_main"]
            else:
                t[0]["flush_main"] = mode
            with (
                self.subTest(mode=mode),
                self.assertRaisesRegex(ValueError, "peer mode"),
            ):
                check(*t)

    def test_postmain_needs_the_whole_poll(self):
        t = trial("postmain", True)
        # Keep both writes before the pause, but move the second segment into
        # another poll. The two polls now meet exactly at a DATA boundary.
        t[1][-4:-1] = [
            "txpoll,20,266,2000,2005,2000000,2005000",
            "txwrite,20,266,3005000,4100000",
            "txpoll,286,16,4101,4102,4101000,4102000",
            "txwrite,286,16,4110000,4120000",
        ]
        with self.assertRaisesRegex(ValueError, "incomplete primary poll"):
            check(*t)

    def test_postmain_cannot_bisect_writes(self):
        t = trial("postmain", True)
        # First write returned. The second still covers the final byte.
        t[1][-1] = "postmain,4100000,5100000"
        with self.assertRaises(ValueError):
            check(*t)


def manifest(folder, case="preread"):
    data, raw, lines, groups = trial(case)
    files = {
        name: b"synthetic"
        for name in ("queue.json", "board.bin", "host.bin", *review.shadow.FILES)
    }
    lines.append("pace rate=2000000 elapsed_ms=6.1 status=0")
    files["pace.log"] = "\n".join(lines).encode()
    files["ingress.csv"] = "\n".join(raw).encode()
    files["router.log"] = (
        b"relay final rate=2000000 switches=1 failures=0 rx_errors=0 retrans=0 rx_bytes=262 tx_acked=1"
    )
    files["mcu.csv"] = (
        b"trigger,980,3032,0\ntick,950,3032,960,961,1,1,900,1,1\nsummary,0,0,1,1,61,61,0,0,0,0,0,0,0,0,0,2000000,10000\n"
    )
    data["trace_sha256"] = {
        name: hashlib.sha256(val).hexdigest() for name, val in files.items()
    }
    for name, val in files.items():
        (folder / name).write_bytes(val)
    (folder / "verified.bin").write_bytes(files["host.bin"])
    (folder / "blocks.json").write_text("[[],[],[],[],[]]")
    (folder / "joint.json").write_text('{"join":{"matched":[{"overwritten":false}]}}')
    (folder / "read.json").write_text(json.dumps(data))
    return data, groups


class IntegrationTests(unittest.TestCase):
    def test_receipt_mode_and_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            data, _ = manifest(folder)
            self.assertIn("ingress.csv", review.capture_files(folder, data))
            for key in (
                "ingress",
                "flush_main",
                "incident",
                "queue_trace",
                "shadow_load",
                "method",
            ):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    review.capture_files(
                        folder, {k: v for k, v in data.items() if k != key}
                    )
            for kw in (
                {"flush_main": 1},
                {"ingress": 1},
                {"method": "dqs"},
                {"sustain": 5},
            ):
                with self.subTest(kw=kw), self.assertRaises(ValueError):
                    review.capture_files(folder, {**data, **kw})
            digests = data["trace_sha256"].copy()
            del digests["ingress.csv"]
            with self.assertRaises(ValueError):
                review.capture_files(folder, {**data, "trace_sha256": digests})
            (folder / "sensors.bin").write_bytes(b"samples")
            digests = {
                **data["trace_sha256"],
                "sensors.bin": hashlib.sha256(b"samples").hexdigest(),
            }
            with self.assertRaises(ValueError):
                review.capture_files(
                    folder, {**data, "sensor_replay": True, "trace_sha256": digests}
                )
            (folder / "ingress.csv").write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "different trial"):
                review.capture_files(folder, data)

    def test_handoff_pulse_without_ingress(self):
        events = {"trigger": [(980, 3032, 0)], "resume": []}
        for case in ingress.PULSES:
            data = trial(case)[0]
            review.clock_checks(data, events, "", "")
            del data["ingress"]
            with self.assertRaises(ValueError):
                review.clock_checks(data, events, "", "")

    def test_stream_review_forwards_trigger_and_points(self):
        # Leave manifest, clock checks, direction/ACK pairing and ingress real.
        # Other subsystems already have independent packet and inference tests.
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            folder = Path(temp)
            _, groups = manifest(folder)
            for obj, name, value in (
                (review, "match_attempts", groups),
                (review, "check_capture", None),
                (review.consume, "correlate", {"matched": [{"overwritten": False}]}),
                (review, "check_incident", {}),
                (review, "ages", ([61], [61])),
                (review.host, "decode", []),
                (review, "check_handlers", {}),
                (review.shadow_review, "check", {}),
            ):
                stack.enter_context(patch.object(obj, name, return_value=value))
            inputs = {}
            result = review.review(folder, inputs=inputs)
            self.assertFalse(result["eligible_for_acceptance"])
            self.assertIs(result["flush_main"], False)
            self.assertEqual(len(inputs["ingress"]), 1)
            for key, value in inputs["ingress"][0].items():
                self.assertEqual(result["trigger_" + key], value)


if __name__ == "__main__":
    unittest.main()
