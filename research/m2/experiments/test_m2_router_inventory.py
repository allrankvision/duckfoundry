import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import m2_router_inventory as inv

UNIT = """ActiveState=active
SubState=running
MainPID=22
InvocationID=0123456789abcdef0123456789abcdef
ExecMainStartTimestampMonotonic=1000"""
PKG = "install ok installed|0.11.0-1|arm64"


class RouterIdentity(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.executable = root / "router"
        self.executable.write_bytes(b"x" * 65531 + b"$/serial/stats")
        self.proc = root / "22"
        self.proc.mkdir()
        (self.proc / "exe").symlink_to(self.executable)
        for item, value in (("PROC", root), ("BINARY", self.executable)):
            mock = patch.object(inv, item, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.argv(
            "--serial-baudrate",
            "115200",
            "--after-ready",
            "unpublished",
            "-p",
            "/dev/ttyHS1",
        )

    def argv(self, *args):
        (self.proc / "cmdline").write_bytes(
            ("\0".join((str(self.executable), *args)) + "\0").encode()
        )

    def run_probe(self, *items):
        with patch.object(inv, "query", side_effect=items or [UNIT, PKG] * 2):
            return inv.inventory()

    def test_disk_strings_do_not_prove_capability(self):
        report = self.run_probe()
        self.assertTrue(report["disk_strings"]["$/serial/stats"])
        self.assertTrue(report["running_file_matches"])
        self.assertEqual(
            report["sha256"], hashlib.sha256(self.executable.read_bytes()).hexdigest()
        )
        self.assertNotIn("unpublished", str(report))
        self.assertEqual(report["explicit_options"]["--serial-baudrate"], "115200")
        for key in ("negotiated_rate", "stats_available", "segment_timing"):
            self.assertIsNone(report[key])

    def test_disk_markers_and_listener_are_not_runtime_proof(self):
        self.executable.write_bytes(b"m2_ack_v2 m2_pair_v1 M2_LOCAL_ACK_HISTORY")
        self.argv("--listen-port=private:1234")
        report = self.run_probe()
        self.assertTrue(report["explicit_options"]["--listen-port"])
        self.assertNotIn("private", str(report))
        self.assertTrue(report["disk_strings"]["m2_ack_v2"])
        self.assertIsNone(report["history_header_available"])
        self.argv("-l", "")
        self.assertFalse(self.run_probe()["explicit_options"]["--listen-port"])

    def test_restart_or_replacement(self):
        for old, new in (
            ("PID=22", "PID=23"),
            ("0123", "0124"),
            ("=1000", "=1100"),
            ("active", "inactive"),
        ):
            with self.assertRaises(ValueError):
                self.run_probe(UNIT, PKG, UNIT.replace(old, new), PKG)
        with self.assertRaises(ValueError):
            self.run_probe(UNIT, PKG, UNIT, PKG.replace("11", "12"))
        (self.proc / "exe").unlink()
        (self.proc / "exe").write_bytes(self.executable.read_bytes())
        with self.assertRaises(ValueError):
            self.run_probe()

    def test_no_proc_permission(self):
        with patch.object(
            Path, "stat", side_effect=[PermissionError(), self.executable.stat()]
        ):
            self.assertIsNone(self.run_probe()["running_file_matches"])

    def test_reject_ambiguous_or_unexpected_flags(self):
        for args in (
            ("-b", "115200", "--serial-baudrate=2000000"),
            ("--serial-port", "/tmp/device"),
            ("--other",),
            ("--listen-port",),
            ("--listen-port=x", "-l", "y"),
        ):
            self.argv(*args)
            with self.assertRaises(ValueError):
                self.run_probe()

    def test_history_profile_is_only_a_screen(self):
        self.assertEqual(self.run_probe()["history_screen"]["status"], "missing_disk_markers")
        self.executable.write_bytes(b" ".join(k.encode() for k in inv.HISTORY_MARKERS))
        for args, status, rates, conflicts in [
            ([], "runtime_header_required", [1000000, 2000000], []),
            (["-l", ""], "runtime_header_required", [1000000, 2000000], []),
            (["-l", "private:1"], "option_conflict", [1000000, 2000000], ["tcp_listener"]),
            (["--serial-protocol=raw"], "option_conflict", [1000000, 2000000], ["raw_protocol"]),
            (["-b", "1000000"], "runtime_header_required", [2000000], []),
            (["--serial-max-baudrate=1000000"], "runtime_header_required", [1000000], []),
            (["--serial-max-baudrate=0"], "option_conflict", [], ["no_m2_fast_rate"]),
            (["-b", "2000000"], "option_conflict", [], ["no_m2_fast_rate"]),
            (["-b", "0115200"], "ambiguous_rate_flags", None, []),
        ]:
            with self.subTest(args=args):
                self.argv("-p", "/dev/ttyHS1", *args)
                report = self.run_probe()
                screen = report["history_screen"]
                self.assertEqual(screen["status"], status)
                self.assertEqual(screen["fast_rates_within_limits"], rates)
                self.assertEqual(screen["option_conflicts"], conflicts)
                self.assertNotIn("private", str(report))
                for key in ("history_header_available", "negotiated_rate", "stats_available"):
                    self.assertIsNone(report[key])
        self.argv()
        self.assertEqual(self.run_probe()["history_screen"]["option_conflicts"], ["no_serial_port"])
        for key in inv.HISTORY_MARKERS:
            self.executable.write_bytes(b" ".join(k.encode() for k in inv.HISTORY_MARKERS if k != key))
            self.argv("-p", "/dev/ttyHS1")
            self.assertEqual(self.run_probe()["history_screen"]["missing_disk_markers"], [key])
        with patch.object(Path, "stat", side_effect=[PermissionError(), self.executable.stat()]):
            self.assertEqual(self.run_probe()["history_screen"]["status"], "unverified_process")

    def test_pid_spaces(self):
        instance = "a" * 64 + " running 33 0 2026-12-20T03:00:00Z"
        root = self.proc.parent
        for name in ("self", "22", "33"):
            (root / name / "ns").mkdir(parents=True)
        host = root / "self/ns/pid"
        host.touch()
        (root / "22/ns/pid").hardlink_to(host)
        app = root / "33/ns/pid"
        app.touch()

        def check(*items):
            with patch.object(inv, "query", side_effect=[UNIT, PKG, *items, UNIT, PKG]) as call:
                result = inv.inventory(app_pid_space=True)["pid_spaces"]
            self.assertEqual(call.call_args_list[2].args[-1], inv.APP_CONTAINER)
            self.assertNotIn("a" * 64, str(result))
            return result

        self.assertNotIn("pid_spaces", self.run_probe())
        split = check(instance, instance)
        self.assertEqual(split["status"], "different")
        self.assertFalse(split["observer_matches_app"])
        app.unlink()
        app.hardlink_to(host)
        shared = check(instance, instance)
        self.assertEqual(shared["status"], "same")
        self.assertTrue(shared["observer_matches_router"])
        self.assertNotEqual(split["instance_sha256"], shared["instance_sha256"])
        self.assertEqual(check(instance, instance.replace(" 0 ", " 1 "))["status"], "changed")
        for failure in (PermissionError(), "bad", instance.replace("running", "paused")):
            self.assertEqual(check(failure)["status"], "unknown")
        app.unlink()
        self.assertEqual(check(instance)["status"], "unknown")
