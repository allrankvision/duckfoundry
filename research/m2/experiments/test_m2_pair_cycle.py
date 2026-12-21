import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_segment_board
import m2_stream_review as stream
import m2_tail_fixture
from m2_window_trace import LIB, replace

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parent / "runs/m2-controller-20261219-p0-rt02/probe01/sketch"
RUN = HERE.parent / "runs/m2-pair-cycle-20261221"


class PairTests(unittest.TestCase):
    @unittest.skipUnless(ARCHIVE.is_dir(), "local rt02 archive required")
    def test_transport(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sketch = root / "sketch"
            m2_segment_board.stage(ARCHIVE, sketch)
            lib = sketch / LIB
            m2_tail_fixture.patch(lib, replace)
            m2_tail_fixture.patch_transport(lib, replace)
            for file in (
                "Arduino.h",
                "Arduino_RPClite.h",
                "zephyr/kernel.h",
                "zephyr/sys/atomic.h",
            ):
                path = root / file
                path.parent.mkdir(exist_ok=True, parents=True)
                path.touch()
            for file, mark in (
                ("seriallink/link.h", "private:"),
                (
                    "seriallink_transport.h",
                    "class SerialLinkTransport final : public ITransport {",
                ),
            ):
                path = lib / file
                path.write_text(replace(path.read_text(), mark, mark + "\npublic:"))
            exe = root / "test"
            subprocess.run(
                [
                    "clang++",
                    "-std=c++17",
                    "-pthread",
                    "-DM2_OFFLINE_REPLAY",
                    "-fsanitize=address,undefined",
                    "-fno-sanitize-recover=all",
                    "-I",
                    root,
                    "-I",
                    lib,
                    HERE / "m2_stream_tools/test_pair.cpp",
                    *sorted((lib / "seriallink").glob("*.cpp")),
                    "-o",
                    exe,
                ],
                check=True,
            )
            self.assertEqual(
                subprocess.check_output([exe], text=True, timeout=10).strip(),
                "48 transport cases passed",
            )

    @unittest.skipUnless(RUN.is_dir(), "local pair cycle required")
    def test_receipts(self):
        import m2_router_pair

        runs = RUN / "even65"
        for policy in ("split", "original"):
            folder = runs / f"1-{policy}" / "1000000-baseline"
            data = json.loads((folder / "read.json").read_bytes())
            files = stream.capture_files(folder, data)
            result = m2_router_pair.simulation(files, data)
            self.assertEqual(result["pair_split"], int(policy == "split"))
            self.assertFalse(result["hardware_clearance"])
            for change in (
                {"pair_policy": "bad"},
                {"pair_callbacks": []},
                {"pair_callbacks": data["pair_callbacks"][::-1]},
            ):
                with self.assertRaises(ValueError):
                    m2_router_pair.simulation(files, data | change)
            forged = files["mcu.csv"].replace(
                b"pair_split,3032,1,", b"pair_split,3032,0,"
            )
            self.assertNotEqual(forged, files["mcu.csv"])
            with self.assertRaisesRegex(ValueError, "pair allocation"):
                m2_router_pair.simulation(files | {"mcu.csv": forged}, data)

    @unittest.skipUnless((RUN / "check13").is_dir(), "local retry trial required")
    def test_final_wait(self):
        import m2_router_pair

        folder = RUN / "check13/1-400/1000000-down"
        data = json.loads((folder / "read.json").read_bytes())
        files = stream.capture_files(folder, data)
        result = m2_router_pair.simulation(files, data)
        self.assertEqual(
            (result["wait_calls"], result["fourth"], result["rescued"]), (1, 1, 1)
        )
        self.assertLessEqual(
            result["first_ack_wire_ns"], result["first_ack_applied_ns"]
        )
        self.assertLess(result["first_ack_applied_ns"], result["final_try_us"] * 1000)
        self.assertLess(result["final_try_us"], 3400)
        for changed in (
            data | {"last_wait_us": 1000},
            {k: v for k, v in data.items() if k != "last_wait_us"},
        ):
            with self.assertRaises(ValueError):
                m2_router_pair.simulation(files, changed)
        bad = files["mcu.csv"].replace(b"last_wait_calls,1", b"last_wait_calls,0")
        with self.assertRaisesRegex(ValueError, "last retry counts"):
            m2_router_pair.simulation(files | {"mcu.csv": bad}, data)
