"""No device, serial interface, systemd or application is contacted."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import m2_router_inventory as router
import m2_router_launch as launch
import m2_router_launch_pack as pack
import m2_runtime_batch as batch
import test_m2_runtime_batch as old
from test_m2_router_inventory import PKG, UNIT

TEMPLATES = pack.templates()


def structured(args, pid=22):
    return json.dumps(
        {
            "type": "a(sasbttttuii)",
            "data": [[args[0], args, False, 1, 2, 0, 0, pid, 0, 0]],
        }
    )


class UnitTests(unittest.TestCase):
    def test_official_templates(self):
        for name, port in (
            ("imola", "/dev/ttyHS1"),
            ("monza", "/dev/ttySTM0"),
            ("base", None),
        ):
            result = launch.describe(TEMPLATES[name], TEMPLATES)
            self.assertEqual(result["template"], name)
            self.assertEqual(result["serial"].get("--serial-port"), port)
            self.assertNotIn("gpioset", str(result))

    def test_argument_filters(self):
        for x in (
            ["/bin/sh", "-c", "private"],
            ["/usr/bin/taskset", "private"],
            ["other", "private"],
            ["arduino-router", "--serial-port", "private"],
            ["arduino-router", "-b", "9600", "-b", "115200"],
            ["arduino-router", "--", "-b", "9600"],
        ):
            v = launch.describe(x, TEMPLATES)
            self.assertIsNone(v["serial"])
            self.assertNotIn("private", str(v))
        hidden = launch.describe(
            ["/opt/private-router", "-b", "1000000", "--after-ready", "private"],
            TEMPLATES,
        )
        self.assertEqual(hidden["program"], "router_variant")
        self.assertIsNone(hidden["template"])
        self.assertNotIn("private", str(hidden))

    def test_flattened(self):
        cmd = TEMPLATES["imola"]
        rendered = (
            "{ path="
            + cmd[0]
            + " ; argv[]="
            + " ".join(cmd)
            + " ; ignore_errors=no ; pid=22 }"
        )
        for raw, expected in (
            (rendered, "imola"),
            (rendered.replace("115200", "2000000"), None),
        ):
            with patch.object(router, "query", side_effect=[FileNotFoundError(), raw]):
                result, _ = launch.configured(TEMPLATES, "22")
            self.assertEqual(result["template_hint"], expected)
            self.assertNotIn("command", result)

    def test_no_systemd_access(self):
        with patch.object(router, "query", side_effect=PermissionError()):
            self.assertEqual(
                launch.configured(TEMPLATES, "22"), ({"source": "unknown"}, None)
            )

    def test_bad_bus(self):
        good = json.loads(structured(TEMPLATES["base"]))
        for obj in ([], {}, good | {"type": "s"}, good | {"data": good["data"] * 2}):
            with self.assertRaises(ValueError):
                launch.bus(json.dumps(obj))

    def test_isolation(self):
        raw = pack.assemble()
        self.assertEqual(pack.assemble(), raw)
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-"],
            input=raw,
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"isolated Python", result.stderr)


class Snapshot(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        exe = root / "arduino-router"
        exe.write_bytes(b"serial-baudrate x")
        self.proc = root / "22"
        self.proc.mkdir()
        (self.proc / "exe").symlink_to(exe)
        (self.proc / "stat").write_text("22 (router) S " + "0 " * 18 + "12345")
        (self.proc / "comm").write_text("arduino-router\n")
        self.enterContext(patch.object(router, "PROC", root))
        self.enterContext(patch.object(router, "BINARY", exe))
        self.enterContext(
            patch.object(router, "pid_spaces", return_value={"status": "unknown"})
        )
        self.templates = {name: [str(exe), *cmd[1:]] for name, cmd in TEMPLATES.items()}
        self.args = self.templates["imola"]
        self.command(self.args)

    def command(self, args):
        (self.proc / "cmdline").write_bytes(("\0".join(args) + "\0").encode())

    def snap(self, **kw):
        first = structured(self.args)
        with patch.object(
            router,
            "query",
            side_effect=[
                UNIT,
                PKG,
                first,
                kw.get("last", first),
                kw.get("unit", UNIT),
                PKG,
            ],
        ):
            result = launch.inspect(self.templates)
        self.assertNotIn("gpioset", str(result))
        self.assertNotIn("private", str(result))
        self.assertIsNone(result["negotiated_rate"])
        self.assertFalse(result["hardware_clearance"])
        return result

    def test_exact(self):
        r = self.snap()
        self.assertTrue(r["argv_matches_service"])
        self.assertEqual(r["runtime_serial"]["--serial-port"], "/dev/ttyHS1")
        self.assertTrue(r["disk_strings"]["serial-baudrate"])

    def test_mismatch(self):
        self.command(["/bin/sh", "-c", "private"])
        r = self.snap()
        self.assertFalse(r["argv_matches_service"])
        self.assertIsNone(r["runtime_serial"])
        self.assertEqual(r["service"]["command"]["template"], "imola")
        self.assertEqual(r["running"]["command"]["program"], "shell")

    def test_permission(self):
        with (
            patch.object(router, "stamp", wraps=router.stamp),
            patch.object(
                Path,
                "stat",
                side_effect=[
                    PermissionError(),
                    PermissionError(),
                    router.BINARY.stat(),
                ],
            ),
        ):
            r = self.snap()
        self.assertIsNone(r["running"]["running_file_matches"])
        self.assertIsNone(r["runtime_serial"])
        self.assertEqual(r["service"]["command"]["template"], "imola")

    def test_restart_or_override(self):
        for kw in (
            {"unit": UNIT.replace("PID=22", "PID=32")},
            {"last": structured(self.templates["monza"])},
        ):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.snap(**kw)


class Transport(unittest.TestCase):
    def test_profile(self):
        for profile in ("router-launch", "M2C3+lease"):
            fake = old.Host()
            fake.setUp()
            self.addCleanup(fake.doCleanups)
            fake.report.update(profile=profile, manifest="systemd-mainpid-v1")
            with patch.object(old, "SCRIPT", pack.assemble()):

                def run_once(fake=fake):
                    return batch.once(
                        fake.dest,
                        old.SCRIPT,
                        serial="known",
                        run=fake.transport,
                        read=lambda _: old.health(),
                        router_only=True,
                    )

                if profile == "router-launch":
                    self.assertEqual(run_once(), fake.report)
                else:
                    with self.assertRaisesRegex(ValueError, "inventory mismatch"):
                        run_once()
            self.assertFalse(fake.route)


class Timing(unittest.TestCase):
    def test_minimum(self):
        from m2_router_rate_review import screen

        r = screen([(99, 12_000_000), (100, 9_000_000)])
        self.assertEqual(r["echo_frame"], 100)
        self.assertEqual(
            r["too_short"],
            {"115200": 2, "230400": 2, "460800": 0, "1000000": 0, "2000000": 0},
        )

    def test_clock_ambiguity(self):
        from m2_router_rate_review import screen

        r = screen([(1, 13_500_000)])
        self.assertEqual(r["too_short"]["230400"], 0)
        self.assertEqual(r["too_short"]["115200"], 1)
        with self.assertRaises(ValueError):
            screen([(1, -10)])
