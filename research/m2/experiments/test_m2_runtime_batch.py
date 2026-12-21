"""No device or real container. Exercise the one-shot path and both isolated scripts."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import m2_router_inventory as router
import m2_runtime_batch as batch
import m2_runtime_inspect as inspect
import m2_stock_match as stock
from test_m2_router_inventory import PKG, UNIT

RUNS = batch.ROOT / "runs"
REPORT = (RUNS / "m2-slot-pack-20261221/final-combined/report.json").read_text()
EXPECTED = json.loads(REPORT)["expected_inventory"]
SCRIPT = batch.assemble(REPORT)
TOKEN = "a" * 64
INSTANCE = (TOKEN, "31", "0", "2026-12-21T01:02:03Z")


def health(name="usb"):
    data = json.loads((RUNS / f"m2-lease-{name}-20261221/health.json").read_bytes())
    data.update(
        mcu_calibrating=False,
        mcu_servo_debug=False,
        last_error="",
        command=[0, 0, 0],
        mcu_runtime={"servo_writes": data.pop("writes")},
    )
    return data


class Host(unittest.TestCase):
    def setUp(self):
        self.dest = Path(self.enterContext(tempfile.TemporaryDirectory())) / "once"
        self.calls = []
        self.route = ""
        self.devices = "List of devices attached\nknown device"
        self.report = {
            "manifest": stock.LEASE_SLOT_INVENTORY,
            "hardware_clearance": False,
            "profile": "M2C3+lease",
        }
        self.failure = None

    def transport(self, *args, timeout, source=None):
        self.assertTrue(0 < timeout <= 20)
        self.calls.append(args)
        if args == ("devices",):
            return self.devices
        if args == ("forward", "--list"):
            return self.route
        self.assertEqual(args[:2], ("-s", "known"))
        tail = args[2:]
        if tail == ("get-serialno",):
            return "known"
        if tail == ("get-state",):
            return "device"
        if tail == ("forward", "--no-rebind", batch.PORT, batch.TARGET):
            self.assertFalse(self.route)
            self.route = "known " + batch.PORT + " " + batch.TARGET
            if self.failure == "bind":
                raise subprocess.TimeoutExpired(args, 4)
        elif tail == ("forward", "--remove", batch.PORT):
            self.assertTrue(self.route)
            self.route = ""
        else:
            self.assertEqual(tail, ("shell", "-T", "python3", "-I", "-B", "-S", "-"))
            self.assertEqual(source, SCRIPT)
            if self.failure == "remote":
                raise subprocess.TimeoutExpired(args, 20)
            return json.dumps(self.report)
        return ""

    def attempt(self, data=None):
        return batch.once(
            self.dest,
            SCRIPT,
            serial="known",
            run=self.transport,
            read=lambda timeout: data or health(),
        )

    def test_previous_idle_and_closed_route(self):
        self.assertTrue(batch.identity())
        self.assertEqual(self.attempt(), self.report)
        self.assertTrue((self.dest / "cleaned.json").exists())
        self.assertFalse(self.route)
        count = len(self.calls)
        with self.assertRaises(FileExistsError):
            self.attempt()
        self.assertEqual(len(self.calls), count)

    def test_power_failure_never_reaches_remote(self):
        with self.assertRaisesRegex(ValueError, "idle"):
            self.attempt(health("inventory"))
        self.assertFalse(self.route)
        self.assertFalse(any("shell" in c for c in self.calls))
        self.assertTrue((self.dest / "health.json").exists())

    def test_health_boundaries(self):
        base = health()
        for key, value in (
            ("enabled", True),
            ("fault_hold", True),
            ("arming", True),
            ("command", [1, 0, 0]),
            ("last_error", "redacted"),
            ("feedback_age_ms", 75),
            ("mcu_watchdog", True),
            ("voltage_age_ms", 3001),
            ("servo_alarms", {"10": 1}),
            ("mcu_calibrating", True),
            ("mcu_runtime", {"servo_writes": 1}),
            ("mcu_servo_debug", True),
            ("raw_mask", 32766),
            ("imu_ok", False),
            ("mcu_seq", 0),
        ):
            with self.subTest(key=key):
                summary, ok = batch.checked_health(base | {key: value})
                self.assertFalse(ok)
                self.assertNotIn("redacted", str(summary))
        for value in (7.49, 8.61, float("nan"), False):
            data = copy.deepcopy(base)
            data["servo_voltage_v"]["10"] = value
            self.assertFalse(batch.checked_health(data)[1])

    def test_unexpected_endpoint(self):
        self.devices += "\nother device"
        with self.assertRaisesRegex(ValueError, "device mismatch"):
            self.attempt()
        self.assertEqual(self.calls, [("devices",)])

    def test_non_owned_forward(self):
        self.route = "known " + batch.PORT + " " + batch.TARGET
        with self.assertRaisesRegex(ValueError, "in use"):
            self.attempt()
        self.assertTrue(self.route)
        self.assertFalse(any("--remove" in c for c in self.calls))

    def test_timeout(self):
        for failure in ("bind", "remote"):
            self.dest = self.dest.parent / failure
            self.failure = failure
            with self.assertRaises(subprocess.TimeoutExpired):
                self.attempt()
            self.assertFalse(self.route)

    def test_mixed_report(self):
        self.report["manifest"] = stock.FIRST_INVENTORY
        with self.assertRaisesRegex(ValueError, "inventory mismatch"):
            self.attempt()
        self.assertFalse(self.route)


class Linux(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_isolated_reader_and_stock_failure(self):
        args = [sys.executable, "-I", "-B", "-S", "-"]
        # Change only the release constant for this empty mock. A difference
        # must prevent access to any process or service.
        self.assertEqual(SCRIPT.count(b"print(json.dumps(check.inspect("), 1)
        prefix, call = SCRIPT.split(b"print(json.dumps(check.inspect(")
        guard = f"""
check.RELEASE=check.Path({str(self.root)!r})
def forbidden(*a,**kw): raise AssertionError("unexpected transport")
check.subprocess.check_output=forbidden
"""
        host = prefix + guard.encode() + b"print(json.dumps(check.inspect(" + call
        r = json.loads(subprocess.check_output(args, input=host, timeout=5))
        self.assertEqual(r["blockers"], ["stock"])
        self.assertFalse(r["hardware_clearance"])
        self.assertEqual(len(r["differences"]), 158)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertNotEqual(
            subprocess.run(
                [sys.executable, "-B", "-"],
                input=host,
                capture_output=True,
                check=False,
                timeout=5,
            ).returncode,
            0,
        )

    def test_base_script_no_import(self):
        import ast

        call = ast.parse(SCRIPT).body[-1]
        raw = ast.literal_eval(call.value.args[0].args[0].args[1])
        (self.root / "sitecustomize.py").write_text("raise RuntimeError('foreign')")
        (self.root / "arduino").mkdir()
        (self.root / "arduino/__init__.py").write_text("raise RuntimeError('foreign')")
        raw = raw.replace(
            b"print(json.dumps(check.base_observation()",
            f"check.SYSTEM=check.Path({str(self.root)!r})\nprint(json.dumps(check.base_observation()".encode(),
        )
        result = subprocess.check_output(
            [sys.executable, "-I", "-B", "-S", "-"], cwd=self.root, input=raw, timeout=5
        )
        self.assertEqual(json.loads(result)["system"]["app_utils"]["owners"], 0)
        self.assertFalse(list(self.root.rglob("*.pyc")))
        with patch.object(subprocess, "check_output", return_value=result) as runner:
            inspect.system_layer(INSTANCE, raw)
            self.assertEqual(
                runner.call_args.args[0][-7:],
                ["-i", TOKEN, "/usr/local/bin/python3", "-I", "-B", "-S", "-"],
            )

    def test_role_labels(self):
        for arg, answer in (
            (b"python3\0-u\0/app/main.py\0secret\0", "main"),
            (b"/venv/python3.13\0-u\0/other/voice_process.py\0", "voice"),
            (b"python\0-c\0main.py\0", "unknown"),
            (b"notpython\0main.py\0", "unknown"),
        ):
            self.assertEqual(inspect.entrypoint(arg), answer)

    def test_cpu(self):
        p = self.root / "31"

        def sample(folder):
            folder.mkdir(parents=True)
            (folder / "stat").write_bytes(
                b"31 (name with ) space) S " + b"0 " * 18 + b"222 0"
            )

        sample(p)
        (p / "cmdline").write_bytes(b"python3\0main.py\0private\0")
        for tid, name in (
            ("31", "python"),
            ("32", "policy50"),
            ("33", "unknown-private"),
        ):
            t = p / "task" / tid
            sample(t)
            (t / "comm").write_text(name)
        with (
            patch.object(router, "PROC", self.root),
            patch.object(router, "_space", return_value=(1, 1)),
            patch.object(router, "_container", return_value=INSTANCE),
            patch.object(
                inspect.os, "sched_getaffinity", create=True, return_value={0}
            ),
            patch.object(router, "query", return_value="PID COMMAND\n31 python3"),
        ):
            result = inspect.cpu_snapshot(INSTANCE)
            self.assertEqual(result[0]["entry"], "main")
            self.assertEqual(
                {r["name"] for r in result[0]["threads"]},
                {"policy50", "unknown", "primary"},
            )
            self.assertNotIn("private", str(result))
            with (
                patch.object(
                    router, "_container", return_value=(TOKEN, "31", "1", "later")
                ),
                self.assertRaisesRegex(ValueError, "changed"),
            ):
                inspect.cpu_snapshot(INSTANCE)

    def test_partial_router_identity(self):
        binary = self.root / "router"
        binary.write_bytes(b"fixture")
        p = self.root / "22"
        p.mkdir()
        (p / "exe").symlink_to(binary)
        (p / "cmdline").write_bytes(
            str(binary).encode() + b"\0--not-supported\0private\0"
        )
        progress = {}
        with (
            patch.object(router, "PROC", self.root),
            patch.object(router, "BINARY", binary),
            patch.object(router, "query", side_effect=[UNIT, PKG]),
            self.assertRaises(ValueError),
        ):
            router.inventory(progress=progress)
        self.assertEqual(progress["stage"], "arguments")
        self.assertEqual(progress["version"], "0.11.0-1")
        self.assertTrue(progress["running_file_matches"])
        self.assertNotIn("private", str(progress))

    def test_stale_app_and_incomplete_router(self):
        with (
            patch.object(inspect.pre, "files", side_effect=[{}, {"test": "modified"}]),
            patch.object(inspect.pre, "release_environment", return_value={}),
            patch.object(inspect, "libraries", return_value={}),
            patch.object(
                router,
                "inventory",
                side_effect=ValueError("unrecognized Router arguments"),
            ),
            patch.object(inspect, "cpu_snapshot", return_value=[]),
            patch.object(router, "_container", side_effect=[INSTANCE, ("other",)]),
            patch.object(inspect, "system_layer") as layer,
        ):
            info = inspect.inspect(EXPECTED, b"")
        layer.assert_not_called()
        self.assertEqual(info["router"]["result"]["reason"], "arguments_unknown")
        self.assertTrue(
            {"snapshot_changed", "router", "application"} <= set(info["blockers"])
        )
        self.assertFalse(info["loaded_modules_verified"])
        self.assertFalse(info["hardware_clearance"])

    def test_complete_local_stream(self):
        # Run the same packed code in isolation with a simulated regular tree
        # and no OS service calls. Branches for actual read errors run separately.
        prefix, call = SCRIPT.split(b"print(json.dumps(check.inspect(")
        replacements = b"""
check.pre.files=lambda root,expected:{}
check.pre.release_environment=lambda root:{"python":"3.13.15"}
check.libraries=lambda site:{"fixture":True}
check.router._container=lambda:('a'*64,'31','0','unused')
check.cpu_snapshot=lambda instance:[{"entry":"voice","threads":[]}]
check.system_layer=lambda instance,source:{"python":[3,13,15],"system":{}}
def simulated(*,app_pid_space,progress):
    assert app_pid_space
    progress.update(stage='arguments',version='0.11.0-1')
    raise ValueError('unrecognized Router arguments')
check.router.inventory=simulated
"""
        raw = prefix + replacements + b"print(json.dumps(check.inspect(" + call
        result = json.loads(
            subprocess.check_output(
                [sys.executable, "-I", "-B", "-S", "-"], input=raw, timeout=4
            )
        )
        self.assertEqual(result["router"]["progress"]["stage"], "arguments")
        self.assertIn("router_unverified", result["blockers"])
        self.assertEqual(result["application"]["cpu"][0]["entry"], "voice")
        self.assertFalse(result["hardware_clearance"])


class Review(unittest.TestCase):
    def test_module_subset_requires_metadata_and_bytes(self):
        from m2_runtime_review import BRICKS_0131, match

        originals = {k: BRICKS_0131[k] for k in stock.PINS["app_utils"]}
        meta = {
            "version": "0.13.1",
            "modules": originals,
            "record_conflicts": [],
            "record_incomplete": [],
            "loaded_version_verified": False,
        }

        def valid(owners=1, files=BRICKS_0131, **changes):
            return match(
                {
                    "app_utils": {
                        "owners": owners,
                        "files": files,
                        "metadata": meta | changes,
                    }
                },
                "app_utils",
                BRICKS_0131,
                "0.13.1",
            )

        self.assertTrue(valid())
        self.assertFalse(valid(owners=2))
        self.assertFalse(valid(files=BRICKS_0131 | {"utils.py": None}))
        self.assertFalse(valid(version="0.13.2"))
        self.assertFalse(valid(record_conflicts=["app.py"]))
        self.assertFalse(valid(modules=stock.PINS["app_utils"]))
