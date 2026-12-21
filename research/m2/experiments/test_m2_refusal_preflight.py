import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import m2_refusal_preflight as pre
import m2_stock_match as stock


class Preflight(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder).resolve()
        self.expected = {
            "regular": {"python/main.py": stock.sha(b"stock")},
            "absent": ["python/new.py"],
        }
        self.raw = json.dumps(self.expected, sort_keys=True, separators=(",", ":"))
        self.enterContext(
            patch.object(stock, "REFUSAL_INVENTORY", stock.sha(self.raw.encode()))
        )
        (self.root / "python").mkdir()
        self.entry = self.root / "python/main.py"
        self.entry.write_bytes(b"stock")
        self.inv = {
            "running_file_matches": True,
            "explicit_options": {},
            "unit": {"MainPID": "2"},
        }
        self.library = self.enterContext(
            patch.object(
                stock,
                "library",
                return_value={"bridge_version_matches": True, "differing": []},
            )
        )

    def test_link_inventory(self):
        self.expected["absent"].append("python/m2_link_reader.py")
        digest = stock.sha(
            json.dumps(self.expected, sort_keys=True, separators=(",", ":")).encode()
        )
        with self.assertRaises(ValueError):
            pre.verify(self.expected)
        with patch.object(stock, "LINK_INVENTORY", digest):
            report = self.run_check(self.inv, self.inv)
            self.assertEqual(report["candidate"], "M2L1")
            self.assertEqual(report["stock_manifest"], digest)
            self.assertFalse(report["hardware_clearance"])
            self.assertFalse(report["link_ids_verified"])

    def test_query_has_distinct_pins(self):
        import m2_bundle_rehearsal as bundle
        import m2_startup_reader as query

        self.assertEqual(bundle.source_id(True, "query"), query.STAMP)
        self.assertNotEqual(bundle.source_id(True, "link"), query.STAMP)
        self.assertNotEqual(
            stock.inventory_pin(True, "link"), stock.inventory_pin(True, "query")
        )
        for pin in (bundle.source_id, stock.inventory_pin):
            with self.assertRaises(ValueError):
                pin(False, "query")
        self.expected["absent"].append("python/m2_startup_reader.py")
        digest = stock.sha(
            json.dumps(self.expected, sort_keys=True, separators=(",", ":")).encode()
        )
        with patch.object(stock, "QUERY_INVENTORY", digest):
            report = self.run_check()
            self.assertEqual(report["candidate"], "M2Q1")
            self.assertIn("router_process_unverified", report["blockers"])
            self.assertFalse(report["hardware_clearance"])

    def test_rx_requires_separate_inventory_and_image(self):
        import m2_bundle_rehearsal as bundle
        import m2_rx_reader as rx
        self.assertEqual(bundle.source_id(True, "rx"), rx.STAMP)
        self.assertNotEqual(bundle.source_id(True, "query"), rx.STAMP)
        self.assertNotEqual(stock.inventory_pin(True, "rx"), stock.inventory_pin(True, "query"))
        for pin in (bundle.source_id, stock.inventory_pin):
            with self.assertRaises(ValueError):
                pin(False, "rx")
        self.expected["absent"].append("python/m2_rx_reader.py")
        digest = stock.sha(json.dumps(self.expected, sort_keys=True, separators=(",", ":")).encode())
        with patch.object(stock, "RX_INVENTORY", digest):
            report = self.run_check()
            self.assertEqual(report["candidate"], "M2X1")
            self.assertFalse(report["hardware_clearance"])

    def run_check(self, *ids):
        return pre.observe(
            self.root,
            self.expected,
            self.root,
            "app",
            "bridge",
            router=Mock(side_effect=ids) if ids else None,
        )

    def test_pid_space_blockers(self):
        def item(status, observer=True, stamp="a"):
            return self.inv | {"pid_spaces": {
                "status": status, "observer_matches_router": observer,
                "observer_matches_app": observer, "instance_sha256": stamp * 64,
            }}

        for status, observer, expected in (
            ("same", True, []),
            ("different", True, ["separate_pid_spaces"]),
            ("unknown", True, ["shared_pid_space_unverified"]),
            ("same", False, ["shared_pid_space_unverified"]),
        ):
            row = item(status, observer)
            result = self.run_check(row, row)
            self.assertEqual(result["blockers"], expected)
            self.assertEqual(result["app_router_pid_spaces"]["status"], status)
            self.assertFalse(result["hardware_clearance"])
        result = self.run_check(item("same"), item("same", stamp="b"))
        self.assertEqual(result["app_router_pid_spaces"]["status"], "changed")
        self.assertIn("router_changed", result["blockers"])
        self.assertIn("shared_pid_space_unverified", result["blockers"])

    def test_router_stages_redact_unknown_input(self):
        for before, after, stages in (
            ("inactive or unidentified Router", "unidentified package",
             ("service_identity", "package_identity")),
            ("unrecognized Router arguments", "running executable differs",
             ("arguments_unknown", "process_mismatch")),
            ("Router changed", "sensitive-argv", ("identity_changed", "unknown")),
        ):
            report = self.run_check(ValueError(before), ValueError(after))
            self.assertEqual(report["router_errors"], dict(zip(("before", "after"), stages)))
            self.assertNotIn("sensitive-argv", json.dumps(report))
            self.assertIn("router:ValueError", report["blockers"])
            self.assertFalse(report["hardware_clearance"])
        report = self.run_check(self.inv, PermissionError("secret"))
        self.assertEqual(report["router_errors"], {"after": "permission"})
        self.assertIn("router_changed", report["blockers"])
        self.assertNotIn("secret", json.dumps(report))

    def test_unclaimed_files_never_establish_ownership(self):
        directory = self.root / "arduino/app_utils"
        directory.mkdir(parents=True)
        (directory / "app.py").write_bytes(b"mock source")
        (directory / "logger.py").write_bytes(b"raise AssertionError")
        with patch.dict(stock.PINS["app_utils"], {"app.py": stock.sha(b"mock source")}):
            result = pre.observe(
                self.root, self.expected, self.root, None, None, router=lambda: self.inv
            )
        libs = result["first"]["libraries"]
        self.assertEqual(libs["app_utils"]["claimants"], 0)
        self.assertEqual(libs["app_utils"]["unclaimed_files"], {
            "app.py": "matches", "logger.py": "different", "peripheral_registry.py": "absent"
        })
        self.assertEqual(set(libs["router_bridge"]["unclaimed_files"].values()), {"unverified"})
        self.assertEqual(result["blockers"], ["app_utils", "router_bridge"])
        self.assertFalse(result["loaded_modules_verified"])
        self.assertFalse(result["hardware_clearance"])

    def test_automatic_ownership(self):
        def run():
            return pre.observe(
                self.root, self.expected, self.root, None, None, router=lambda: self.inv
            )

        self.assertEqual(run()["blockers"], ["app_utils", "router_bridge"])
        for name, key in (
            ("a", "app_utils/app.py"),
            ("b", "router_bridge/bridge.py"),
            ("c", "router_bridge/dispatch.py"),
        ):
            folder = self.root / f"arduino_{name}-1.dist-info"
            folder.mkdir()
            (folder / "RECORD").write_text(f"arduino/{key},,\n")
        result = run()
        self.assertEqual(result["blockers"], ["router_bridge"])
        self.assertEqual(
            result["first"]["libraries"]["router_bridge"], {"claimants": 2}
        )
        (folder / "RECORD").write_text("bad")
        self.assertEqual(run()["blockers"], ["app_utils", "router_bridge"])
        (folder / "RECORD").write_text("other,,\n")
        self.library.return_value["record_conflicts"] = ["app.py"]
        self.assertEqual(run()["blockers"], ["app_utils", "router_bridge"])

    def test_manifest(self):
        self.assertEqual(
            pre.manifest(
                "Packed 1\n" + json.dumps({"expected_inventory": self.expected})
            ),
            self.expected,
        )
        with patch.object(stock, "read") as read, self.assertRaises(ValueError):
            pre.files(self.root, dict(self.expected, absent=[]))
        read.assert_not_called()

    def test_missing_and_changed(self):
        self.entry.write_bytes(b"raise Exception")
        (self.root / "python/new.py").write_bytes(b"")
        self.assertEqual(
            pre.files(self.root, self.expected),
            {"python/main.py": "modified", "python/new.py": "unexpected"},
        )
        self.entry.unlink()
        self.assertEqual(
            pre.files(self.root, self.expected)["python/main.py"], "missing"
        )
        (self.root / "python").rename(self.root / "gone")
        self.assertEqual(
            set(pre.files(self.root, self.expected).values()),
            {"unverified:FileNotFoundError"},
        )

    def test_unverified(self):
        for signal in (None, False):
            row = self.inv | {"running_file_matches": signal, "explicit_options": None}
            self.assertEqual(
                self.run_check(row, row)["blockers"],
                ["router_arguments_unverified", "router_process_unverified"],
            )
        self.assertTrue(self.run_check()["blockers"])
        error = subprocess.TimeoutExpired("mock", 1)
        self.assertIn("router:TimeoutExpired", self.run_check(error, error)["blockers"])

    def test_changed_between_reads(self):
        def touch(*args):
            self.entry.write_bytes(b"new")
            return {"bridge_version_matches": False, "differing": ["app.py"]}

        self.library.side_effect = touch
        result = self.run_check(self.inv, self.inv | {"unit": {"MainPID": "3"}})
        self.assertEqual(
            set(result["blockers"]),
            {
                "stock",
                "router_changed",
                "snapshot_changed",
                "app_utils",
                "router_bridge",
            },
        )
        self.assertEqual(result["first"]["differences"], {})
        self.assertEqual(
            result["second"]["differences"], {"python/main.py": "modified"}
        )

    def test_history_screen_requires_stable_inventory(self):
        row = self.inv | {"history_screen": {"status": "runtime_header_required"}}
        stable = self.run_check(row, row)
        self.assertEqual(stable["router_history_screen"], "runtime_header_required")
        self.assertFalse(stable["router_history_verified"])
        changed = self.run_check(row, row | {"unit": {"MainPID": "7"}})
        self.assertEqual(changed["router_history_screen"], "unverified_process")
        self.assertIn("router_changed", changed["blockers"])
        self.assertFalse(changed["router_history_verified"])

    def test_no_clearance(self):
        result = self.run_check(self.inv, self.inv)
        self.assertEqual(result["blockers"], [])
        self.assertIsNone(result["second"])
        for key in (
            "loaded_modules_verified",
            "link_ids_verified",
            "hardware_clearance",
        ):
            self.assertIs(result[key], False)

    def test_isolated_package(self):
        import io
        import sys
        import zipfile

        import m2_pack_preflight as pack

        blob = pack.build(self.raw)
        self.assertEqual(
            blob,
            pack.build(
                json.dumps({"expected_inventory": self.expected, "extra": "omit"})
            ),
        )
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            self.assertEqual(
                set(z.namelist()),
                {
                    "__main__.py",
                    "m2_stock_match.py",
                    "m2_refusal_preflight.py",
                    "m2_router_inventory.py",
                },
            )
        tool = self.root / "check.pyz"
        tool.write_bytes(blob)
        (self.root / "m2_stock_match.py").write_text(
            "raise RuntimeError('wrong module')"
        )
        for flags in (["-I", "-B", "-S"], ["-I", "-S"]):
            result = subprocess.run(
                [sys.executable, *flags, tool, "--help"],
                cwd=self.root,
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if "-B" in flags:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("--router", result.stdout)
            else:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("use python3 -I -B -S", result.stderr)

    def test_cache_hints_never_verify_libraries(self):
        cache = self.root / ".cache"
        (cache / ".venv").mkdir(parents=True)
        cfg = cache / ".venv/pyvenv.cfg"
        cfg.write_text("version_info = 3.13.15\ninclude-system-site-packages = true\n")
        template = cache / "app-compose.tmpl.yaml"
        template.write_text("    image: ghcr.io/arduino/app-bricks/python-apps-base:0.13.1\n")
        result = pre.observe(self.root, self.expected, None, None, None, router=lambda: self.inv)
        self.assertEqual(result["blockers"], ["app_utils", "router_bridge"])
        self.library.assert_not_called()
        env = result["first"]["release_environment"]
        self.assertEqual(env["template_base_tag"], "0.13.1")
        self.assertTrue(env["inherits_system_packages"])
        self.assertEqual(len(env["venv_modules"]), 10)
        module = cache / ".venv/lib/python3.13/site-packages/arduino/app_utils/app.py"
        module.parent.mkdir(parents=True)
        module.write_text("raise RuntimeError('do not import')")
        files = pre.release_environment(self.root)["venv_modules"]
        self.assertEqual(files["app_utils/app.py"], "different")
        self.assertEqual(files["app_utils/logger.py"], "absent")
        self.assertEqual(files["router_bridge/bridge.py"], "unverified:FileNotFoundError")
        template.write_text(template.read_text() * 2)
        self.assertIsNone(pre.release_environment(self.root)["template_base_tag"])
        cfg.write_text(cfg.read_text() + "version_info = 3.13.14\n")
        with self.assertRaises(ValueError):
            pre.release_environment(self.root)
        cfg.unlink()
        cfg.symlink_to(self.entry)
        with self.assertRaises(ValueError):
            pre.release_environment(self.root)

    def test_stream_isolated(self):
        import sys

        import m2_pack_preflight as pack

        data = pack.build(self.raw, stream=True)
        self.assertEqual(data, pack.build(self.raw, stream=True))
        (self.root / "m2_stock_match.py").write_text("raise RuntimeError('wrong module')")
        for flags, args, status in [
            (["-I", "-B", "-S"], ["--help"], 0),
            (["-I", "-S"], ["--help"], 1),
            (["-I", "-B", "-S"], ["root"], 2),
            (["-I", "-B", "-S"], ["root", "--release-env", "--app-pid-space"], 2),
            (["-I", "-B", "-S"], ["root", "--discover"], 2),
            (["-I", "-B", "-S"], ["root", "site", "app", "--discover"], 2),
            (["-I", "-B", "-S"], ["root", "site", "--release-env"], 2),
        ]:
            run = subprocess.run([sys.executable, *flags, "-", *args], input=data,
                                 capture_output=True, cwd=self.root, timeout=5, check=False)
            self.assertEqual(run.returncode, status, run.stderr)
            self.assertNotIn(b"wrong module", run.stderr)
            if not status:
                self.assertIn(b"--release-env", run.stdout)
        self.assertFalse((self.root / "__pycache__").exists())
