import json
import struct
import unittest
from pathlib import Path
from unittest.mock import patch

import m2_segment_reader as reader
import m2_terminal_reader as terminal
from test_m2_terminal_trace import ARGS, TAG

BOOT = bytes(range(16))
BASE = Path(__file__).resolve().parents[1] / "runs/m2-goal-p0segments-20261221"
KW = {"startup": BOOT, "link_ids": (1, 2), "session": 8}
BIND = b"M2I2" + TAG + reader.STAMP + BOOT


class Segments(unittest.TestCase):
    def test_terminal(self):
        args = ARGS | {"binding": BIND, "startup": BOOT, "segment_board": True}
        terminal.validate(**args)
        for change in [
            {"startup": None},
            {"retry_board": True},
            {"segment_board": False},
            {"binding": BIND[:-1] + b"x"},
        ]:
            with self.assertRaises(ValueError):
                terminal.validate(**(args | change))

    def parse(self, extra, state):
        words = [
            reader.MAGIC,
            11,
            96,
            1,
            *struct.unpack("<4I", BOOT),
            *([0] * 7),
            *extra,
        ]
        with patch.object(
            reader.gates,
            "decode",
            return_value=[{"snapshot": state, "expected_session": 8}],
        ):
            return reader.decode(words, [], [], **KW)[0]

    def test_wrap(self):
        state = {"acknowledged": 252, "queued": 4, "sent": 3, "retransmits": 0}
        extra = [1, 2, 256, 0]
        self.assertEqual(self.parse(extra, state)["oldest_sent"], 253)
        for bad in [[2, 1, 256, 0], [1, 2, 0, 0], [1, 2, 256, 1]]:
            with self.assertRaises(ValueError):
                self.parse(bad, state)
        for bad in [None, state | {"retransmits": 1}]:
            with self.assertRaises(ValueError):
                self.parse(extra, bad)
        self.assertNotIn("allocated", self.parse([0] * 4, None))

    def test_ack_boundary(self):
        row = {
            "snapshot": {"acknowledged": 1, "sent": 0, "locked_us": 4},
            "ack_processed_us": 3,
            "channel": 1,
        }
        segment = {"segment": 1, "ack_through": 1, "applied_ns": 3500}
        reader.match([row], {"waiting": [], "segments": [segment]}, 100)
        for change in [{"ack_through": 2}, {"applied_ns": 4100}]:
            with self.assertRaises(ValueError):
                reader.match(
                    [row], {"waiting": [], "segments": [segment | change]}, 100
                )

    @unittest.skipUnless(
        (BASE / "combined/1000000-link/read.json").exists(), "local G2 archive"
    )
    def test_pages(self):
        folder = BASE / "combined/1000000-link"
        rt, raw, _, marker = json.loads((folder / "blocks.json").read_text())
        blob = (folder / "board.bin.segments").read_bytes()
        words = list(struct.unpack(f"<{len(blob) // 4}I", blob))
        words[4:8] = struct.unpack("<4I", BOOT)
        marker[1:5] = struct.unpack("<4I", TAG)
        memory = {135: rt, 277: raw, 3239: marker, 4202: words}

        def span(start, n):
            b = max(k for k in memory if k <= start)
            return memory[b][start - b : start - b + n]

        span.tag = TAG
        kw = {
            "binding": BIND,
            "startup": BOOT,
            "link_ids": words[15:17],
            "session": marker[5],
            "reconnects": marker[6],
        }
        self.assertEqual(len(reader.read_frozen(span, **kw)), words[3])
        for change in [
            {"session": 1},
            {"reconnects": 1},
            {"startup": BOOT[::-1], "binding": BIND[:-16] + BOOT[::-1]},
        ]:
            with self.assertRaises(ValueError):
                reader.read_frozen(span, **(kw | change))
