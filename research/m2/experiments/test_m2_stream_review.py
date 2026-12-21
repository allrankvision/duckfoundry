"""Synthetic checks for the offline segment/acknowledgement reviewer."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import m2_stream_review as review


def frame(direction, t, kind, seq, ack, size=0):
    return f"wire,{direction},{t},{t + 1},{t + 2},{t + 3},{kind},{seq},{ack},4,{size}"


class ReviewTests(unittest.TestCase):
    def test_single_diagnostic_move(self):
        groups = {}
        events = {"try": [], "phase": []}
        callbacks = []
        for seq in range(3000, 3064):
            counter = seq - 3000 + 118
            events["phase"].append((seq, counter, 151))
            for ch, size, due in (
                (0, 262, True),
                (5, 240, counter in (124, 144, 164)),
                (6, 263, counter == 153),
                (7, 52, counter in (126, 146, 166)),
                (10, 130, counter in (120, 130, 140, 151, 160, 170, 180)),
            ):
                if due:
                    t = seq * 10000 + ch * 10
                    row = review.Attempt(
                        t, seq, ch, 1, 512, 2, 2, 8, 0, 0, 0, 0, 0, size, t + 2
                    )
                    events["try"].append(row)
                    groups[seq, ch] = [row]
                    if ch == 10:
                        callbacks.append((t * 1000, "duck_diagnostics", 108))
        result = review.diagnostic_phase(events, groups, 151, callbacks)
        self.assertEqual(result["diag_gap_us"], 110000)
        self.assertEqual(result["diag_host_gap_ns"], 110000000)
        with self.assertRaisesRegex(ValueError, "callbacks"):
            review.diagnostic_phase(events, groups, 151, callbacks[:-1])
        with self.assertRaisesRegex(ValueError, "counter"):
            review.diagnostic_phase(events, groups, 150, callbacks)
        groups[3032, 10] = groups.pop((3033, 10))
        with self.assertRaisesRegex(ValueError, "placement"):
            review.diagnostic_phase(events, groups, 151, callbacks)

    def test_followup_trace(self):
        pub = SimpleNamespace(
            source=3034, outcome=review.host.PUBLISHED, sample_us=100, ordinal=12
        )
        tx = SimpleNamespace(
            source=3034, outcome=review.host.SENT, command=21, sample_us=100, ordinal=13
        )
        reply = {
            "source": 3034,
            "host_order": 13,
            "command": 21,
            "tick": 3040,
            "adopt_age_us": 60100,
            "overwritten": False,
        }

        def trace(rows, matches, sent=True):
            return review.diagnostic_followup(rows, matches, 3034, sent)[
                "followup_status"
            ]

        self.assertEqual(trace([], [], False), "missing")
        self.assertEqual(trace([pub], []), "unused")
        self.assertEqual(trace([pub, tx], [reply]), "taken")
        self.assertEqual(
            trace(
                [pub, tx],
                [reply | {"tick": None, "adopt_age_us": None, "overwritten": True}],
            ),
            "overwritten",
        )
        for rows, matches in (
            ([], []),
            ([pub, tx], []),
            ([pub], [reply]),
            ([pub, tx], [reply | {"command": 22}]),
            ([pub, tx], [reply | {"source": 3033}]),
            ([pub, pub], []),
        ):
            with (
                self.subTest(rows=rows, matches=matches),
                self.assertRaises(ValueError),
            ):
                trace(rows, matches)

    def test_diagnostic_wait_for_success(self):
        self.check_diagnostic_schedule(152, 152, 512, 3040, 170000)

    def test_invalid_pause_report(self):
        for slot, count in [(151, 153), (152, 154), (154, 155), (150, 150.0)]:
            with self.subTest(slot=slot, count=count), self.assertRaisesRegex(
                ValueError, "pause report"
            ):
                review.diagnostic_phase({}, {}, slot, [], pause_report=count)

    def test_diagnostic_after_pair(self):
        self.check_diagnostic_schedule(154, 154, 1024, 3042, 190000)
        self.check_diagnostic_schedule(154, 155, 768, 3043, 200000)
        with self.assertRaisesRegex(ValueError, "placement"):
            self.check_diagnostic_schedule(154, 154, 768, 3042, 190000)
        with self.assertRaisesRegex(ValueError, "placement"):
            self.check_diagnostic_schedule(154, 155, 1024, 3043, 200000)

    def check_diagnostic_schedule(self, slot, actual, room, tick, gap):
        groups = {}
        events = {"try": [], "phase": []}
        callbacks = []
        counter = 117
        for seq in range(3000, 3064):
            events["phase"].append((seq, counter, slot))
            lost = 3035 <= seq <= 3039
            for ch, size, due in (
                (0, 262, True),
                (5, 240, counter in (124, 144, 164)),
                (6, 263, counter == 153),
                (7, 52, counter in (126, 146, 166)),
                (10, 130, counter in (120, 130, 140, actual, 160, 170, 180)),
            ):
                if due and not (ch and lost):
                    t = seq * 10000 + ch * 10
                    row = review.Attempt(
                        t,
                        seq,
                        ch,
                        1,
                        0 if lost else room if counter == 154 and not ch else 512,
                        2,
                        2,
                        8,
                        0,
                        0,
                        0,
                        0,
                        3 if lost else 0,
                        size,
                        t + 2,
                    )
                    events["try"].append(row)
                    groups[seq, ch] = [row]
                    if ch == 10:
                        callbacks.append((t * 1000, "duck_diagnostics", 108))
                    elif ch == 6:
                        callbacks.append((t * 1000, "duck_pair", 248))
            counter += int(not lost)
        result = review.diagnostic_phase(events, groups, slot, callbacks, trigger=3033)
        self.assertEqual(result["diag_tick"], tick)
        self.assertEqual(result["diag_gap_us"], gap)
        if slot == 154:
            missing = [row for row in callbacks if row[1] != "duck_pair"]
            with self.assertRaisesRegex(ValueError, "pair callbacks"):
                review.diagnostic_phase(events, groups, slot, missing, trigger=3033)
        with self.assertRaisesRegex(ValueError, "counter"):
            review.diagnostic_phase(events, groups, slot, callbacks, trigger=3032)

    def test_process_observer(self):
        from m2_router_timing import PREFLIGHT
        from test_m2_router_timing import sample, sparse

        header = sparse(10, [])
        before = sample(10) | {PREFLIGHT: header.hex()}
        files = {"before.json": json.dumps(before), "mcu.csv": b""}
        prefix = b"\x94\x01\x02\xc0\x88\xa9m2_ack_v2\xc4\x40" + header[:15]
        note = {
            "mode": "partial",
            "exit": 73,
            "pid": 14,
            "parent": 11,
            "requested": "",
            "prefix": prefix.hex(),
        }
        review.check_process(note, "partial", files)
        for changes in (
            {"exit": 0},
            {"pid": 11},
            {"mode": "complete"},
            {"requested": "01000000"},
            {"prefix": prefix[:-1].hex()},
            {"prefix": (prefix[:2] + b"\x01" + prefix[3:]).hex()},
            {"prefix": (prefix[:-1] + b"\xff").hex()},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                review.check_process(note | changes, "partial", files)
        for name in ("history.bin", "history.json"):
            with self.assertRaises(ValueError):
                review.check_process(note, "partial", files | {name: b"stale"})
        with tempfile.TemporaryDirectory() as td:
            data = {
                "observer_process": "partial",
                "router_observer": True,
                "router_timing": True,
                "history_preflight": True,
                "router_history": True,
            }
            with self.assertRaisesRegex(ValueError, "partial history files"):
                review.capture_files(Path(td), data)
            del data["router_history"]
            (Path(td) / "history.bin").write_bytes(b"unexpected")
            with self.assertRaisesRegex(ValueError, "partial history files"):
                review.capture_files(Path(td),data)

    def test_observer_takes(self):
        lines = [
            "rx,11,1,9,0",
            "rx,12,2,10,1",
            "tick,13,3,14,15,2,2,10,1,1",
            "rx,16,3,14,0",
            "rx,17,4,0,1",
            "stop,18,4,2",
        ]
        self.assertEqual(
            review.observer_takes(lines),
            ([(1, 9), (2, 10), (3, 14), (4, 0)], {(3, 14)}, {(2, 10)}, {(3, 14)}),
        )
        for bad in (
            lines[:-1],
            lines + lines[:1],
            lines[1:],
            [*lines[:2], "tick,13,3,14,15,2,1,9,1,1", *lines[3:]],
            [*lines[:-1], "stop,18,4,1"],
            [*lines[:-1], "stop,16,4,2"],
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                review.observer_takes(bad)

    def test_startup_reply(self):
        from m2_link_reader import STAMP

        tag = bytes(range(32, 48))
        seed = bytes(range(32))
        reply = b"M2I2" + tag + STAMP + seed[:16]
        self.assertEqual(review.verify_startup(seed, reply, tag), seed[:16])
        for bad in (
            seed[:16],
            seed + tag,
            seed[:16] * 2,
            tag * 2,
            tag + seed[16:],
            seed[::-1],
        ):
            with self.subTest(seed=bad), self.assertRaises(ValueError):
                review.verify_startup(bad, reply, tag)
        for i in range(100):
            bad = bytearray(reply)
            bad[i] ^= 1
            with self.subTest(index=i), self.assertRaises(ValueError):
                review.verify_startup(seed, bytes(bad), tag)
        with self.assertRaises(ValueError):
            review.verify_startup(seed, reply, tag[::-1])

    def test_no_manifest_or_mixed_trial_is_not_a_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = ("pace.log", "router.log", "mcu.csv", "host.bin", "board.bin")
            with self.assertRaisesRegex(ValueError, "manifest"):
                review.capture_files(root, {})
            for name in files:
                (root / name).write_bytes(b"same rate, trigger 3032")
            hashes = {
                name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                for name in files
            }
            receipt = {"trace_sha256": hashes}
            for name in files:
                copy = review.capture_files(root, receipt)
                (root / name).write_bytes(b"same rate, trigger 3040")
                with self.assertRaisesRegex(ValueError, "different trial"):
                    review.capture_files(root, receipt)
                (root / name).write_bytes(copy[name])

    def test_queue_is_bound_to_the_trial(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hashes = {}
            for name in ("pace.log", "router.log", "mcu.csv", "host.bin", "board.bin"):
                (root / name).write_bytes(b"original")
                hashes[name] = hashlib.sha256(b"original").hexdigest()
            receipt = {"queue_trace": True, "trace_sha256": hashes}
            with self.assertRaisesRegex(ValueError, "manifest"):
                review.capture_files(root, receipt)
            hashes["queue.json"] = hashlib.sha256(b"original").hexdigest()
            (root / "queue.json").write_bytes(b"other run")
            with self.assertRaisesRegex(ValueError, "different trial: queue"):
                review.capture_files(root, receipt)
            del receipt["queue_trace"]
            with self.assertRaisesRegex(ValueError, "manifest"):
                review.capture_files(root, receipt)

    def test_queue_matches_each_handler_and_published_state(self):
        expected = [(3000, 4), (3001, 8)]
        events = [
            SimpleNamespace(
                source=i,
                sample_us=t,
                outcome=review.host.PUBLISHED,
                requested=r,
                release_hi=r + 1,
            )
            for (i, t), r in zip(expected, (10, 20))
        ]
        data = {
            "method": "duck_state",
            "case": "baseline",
            "clocks": {"start": 1, "stop": 24},
            "handlers": [[3000, 4, 6, 9], [3001, 8, 17, 19]],
        }
        first = ["duck_state", 3000, 4, 3, 5, True]
        second = ["duck_state", 3001, 8, 4, 12, True]

        def check(rows):
            return review.check_handlers(data, expected, events, json.dumps(rows))

        # Submit can overlap the preceding handler. Execution cannot.
        self.assertEqual(check([first, second])["queue_max_us"], 0.008)
        for rows in ([first], [second, first], [first, first]):
            with self.assertRaises(ValueError):
                check(rows)
        for index, bad in enumerate(
            [["dqs"], [3000], [9, 8.0], [2, 13], [10, 18, None], [False, 1]]
        ):
            for value in bad:
                changed = second.copy()
                changed[index] = value
                with self.assertRaises(ValueError):
                    check([first, changed])

    def test_handler_clock_uses_each_publication(self):
        expected = [(3000, 4), (3001, 8)]
        events = [
            SimpleNamespace(
                source=i,
                sample_us=t,
                outcome=review.host.PUBLISHED,
                requested=r,
                release_hi=r + 1,
            )
            for (i, t), r in zip(expected, (10, 20))
        ]

        def check(start, end, next_start):
            data = {
                "case": "baseline",
                "handlers": [(3000, 4, start, end), (3001, 8, next_start, 20)],
            }
            review.check_handlers(data, expected, events)

        check(0, 10, 11)
        for times in [
            (-1, 2, 11),
            (6, 5, 11),
            (0, 11, 12),
            (0, 10, 10),
            (10**12, 10**12 + 1, 11),
        ]:
            with (
                self.subTest(times=times),
                self.assertRaisesRegex(ValueError, "handler timing"),
            ):
                check(*times)

    def test_overlap_needs_evidence_in_the_requested_direction(self):
        pulse = "wire_pause to_cpp start_ns=10 end_ns=60"
        early = review.Frame(0, 1, 2, 3, 1, 0, 0, 4, 255)
        ack = review.Frame(10, 59, 60, 63, 2, 0, 1, 8, 0)
        partial = ack._replace(first_out=59)
        trigger = SimpleNamespace(reason=0, acknowledged=0, queued=1)

        def check(frame, case="down"):
            return review.wire_overlap(
                {"case": case}, pulse, [early, early], [partial, frame], {0, 1}, trigger
            )

        self.assertEqual(check(ack), [1])
        self.assertEqual(
            review.wire_overlap(
                {"case": "down"}, pulse, [early, early], [partial, ack], {0}, trigger
            ),
            [],
        )
        for bad in [partial, ack._replace(first_in=9), ack._replace(last_in=60)]:
            with (
                self.subTest(bad=bad),
                self.assertRaisesRegex(ValueError, "missed trigger"),
            ):
                check(bad)
        with self.assertRaisesRegex(ValueError, "missed trigger"):
            check(ack, "up")
        trigger.reason = 3
        with self.assertRaisesRegex(ValueError, "missing wire trigger"):
            check(ack)

    def test_prefix_piggyback_delayed_and_wrapped_ack(self):
        # A data packet sent the other way may also acknowledge a whole
        # window. The same numerical ACK in the next lap is another frame.
        frames = []
        for i in range(65):
            for j in range(4):
                frames.append(
                    frame("to_go", i * 30 + j * 5, 1, (4 * i + j) % 256, i, 255)
                )
            frames.append(frame("to_cpp", i * 30 + 20, 1, i, (4 * i + 4) % 256, 64))
            frames.append(frame("to_cpp", i * 30 + 25, 2, 0, (4 * i + 4) % 256))
        sent, acks = review.pair_frames(frames)
        self.assertEqual(len(sent), 260)
        self.assertEqual(len(acks), 260)
        self.assertEqual(acks[0].ack, acks[-1].ack)
        self.assertIsNot(acks[0], acks[-1])
        self.assertIs(acks[256], acks[259])
        self.assertEqual(acks[255].ack, 0)
        self.assertEqual(acks[256].first_in, 1940)
        self.assertEqual(sent[-1].residence, 3)

    def test_ambiguous_segments_fail(self):
        sent = frame("to_go", 1, 1, 0, 0, 256)
        reply = frame("to_cpp", 10, 1, 0, 1, 74)
        for broken in (
            [reply, sent],
            [sent, frame("to_cpp", 2, 1, 0, 1, 74)],
            [sent, reply, frame("to_go", 30, 2, 0, 1, 1)],
            [sent, sent, reply],
            [sent, reply, frame("to_go", 30, 1, 0, 1, 255)],
            [sent, reply, frame("to_go", 30, 1, 2, 1, 255)],
            [sent, reply, frame("to_go", 30, 4, 0, 0, 9)],
            [sent, reply, frame("to_go", 30, 3, 0, 1)],
            [sent, reply, frame("to_cpp", 30, 2, 0, 2)],
            [sent, reply, frame("to_cpp", 30, 2, 0, 0)],
            [sent, reply, "wire,to_go,40,41,42,39,1,1,1,4,20"],
        ):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                review.pair_frames(broken)

    def test_zero_or_one_link_reader(self):
        data = {"trigger_seq": 3032, "case": "router", "stall_ms": 65}
        events = {"trigger": [(700, 3032, 0)], "resume": []}

        def pause(elapsed, rx):
            return f"router_pause requested_us=65000 elapsed_us={elapsed} read_B=40 received_before_B=41 received_after_B={rx}"

        self.assertEqual(review.clock_checks(data, events, "", pause(65001, 200)), 160)
        for bad in [
            "",
            pause(64999, 200),
            pause(65001, 40),
            pause(65001, 2089),
            pause(65001, 200) * 2,
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                review.clock_checks(data, events, "", bad)

    def test_previous_expires_on_replacement_tick(self):
        # source age old = 75 ms even though replacement is only 1 ms old.
        ticks = [
            (0, 3000, 0, 2000, 1, 1, 1000, 1, 1),
            (0, 3001, 0, 76000, 1, 2, 75000, 1, 1),
        ]
        summary = (0, 0, 2, 2, 75000, 1000, 1, 0)
        self.assertEqual(review.ages(ticks, summary), ([75000], [1000, 1000]))
        with self.assertRaises(ValueError):
            review.ages(ticks, (0, 0, 2, 2, 1000, 1000, 0, 0))
