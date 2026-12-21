"""No robot endpoints. Only disposable temp directories and local compiler inputs."""

import unittest
from pathlib import Path

from m2_bundle_rehearsal import disk_cases, host_files, snapshot, traced


class BundleTests(unittest.TestCase):
    def test_interrupted_restore_add_modify_and_keep(self):
        original = {"mock/a": b"one", "mock/b": b"two"}
        updated = original | {"mock/a": b"edited", "mock/c": b"added"}
        self.assertEqual(disk_cases(original, updated), 4)
        self.assertEqual(disk_cases(original, original), 0)

    def test_no_path_escape_or_loss(self):
        for key in ("../fault", "/mock/a", "name", "a/../b", "a//b"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "unsafe"):
                disk_cases({}, {key: b"bad"})
        with self.assertRaisesRegex(ValueError, "missing original"):
            disk_cases({"path/a": b"old"}, {})

    def test_unrecognized_host_is_never_compiled(self):
        with self.assertRaisesRegex(ValueError, "host version"):
            host_files(
                {"python/controller.py": b"no", "python/posture_cockpit.py": b"no"}, {}
            )

    def test_snapshot_rejects_links(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a").write_bytes(b"x")
            (root / "b").symlink_to("a")
            with self.assertRaisesRegex(ValueError, "link"):
                snapshot(root)

    def test_raw_callback_wrapper_is_valid_source(self):
        old = "def receive(self, raw):\n        return raw"
        body = traced(old, old, "receive", "self")
        compile("class Demo:\n    " + body, "<test>", "exec")
        self.assertIn("self._plain_receive(raw)", body)


class SupplementTests(unittest.TestCase):
    def test_only_identical_named_inputs(self):
        import tarfile
        from io import BytesIO

        import m2_bundle_rehearsal as bundle

        names = sorted(bundle.SUPPLEMENT)
        expected = {key: bundle.sha(key.encode()) for key in names}

        def archive(keys, *, link=False):
            out = BytesIO()
            with tarfile.open(fileobj=out, mode="w:gz") as tar:
                for key in keys:
                    entry = tarfile.TarInfo("./" + key)
                    data = key.encode()
                    if link and key == names[0]:
                        entry.type = tarfile.SYMTYPE
                        entry.linkname = names[1]
                    else:
                        entry.size = len(data)
                    tar.addfile(entry, BytesIO(data))
            return out.getvalue()

        blob = archive([*names, "sketch/sketch.ino", "python/main.py"])
        self.assertEqual(
            bundle.select_inputs(blob, expected), {k: k.encode() for k in names}
        )
        for wrong in (
            archive(names[:-1]),
            archive([*names, names[0]]),
            archive(names, link=True),
        ):
            with self.assertRaises(ValueError):
                bundle.select_inputs(wrong, expected)
        with self.assertRaisesRegex(ValueError, "wrong supplement"):
            bundle.select_inputs(blob, expected | {names[0]: "0" * 64})

    def test_full_scope_before_supplement(self):
        import json
        import tempfile
        from unittest.mock import patch

        import m2_bundle_rehearsal as bundle

        expected = {
            "regular": dict.fromkeys(bundle.SUPPLEMENT, "1" * 64)
            | {"test/a": bundle.sha(b"original")},
            "absent": ["test/b"],
        }
        pin = bundle.sha(
            json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()
        )
        before = {"test/a": b"original"}
        after = before | {"test/b": b"new"}
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(bundle.stock_match, "INVENTORY", pin),
        ):
            path = Path(temp).resolve() / "backup"
            path.write_bytes(b"unrecognized")
            for bad_before, bad_after, why in [
                (before, after, "unrecognized supplemental archive"),
                (before, before, "wrong baseline scope"),
                ({"test/a": b"changed"}, after, "wrong baseline bytes"),
                (before, after | {"test/c": b"extra"}, "wrong baseline scope"),
            ]:
                with self.assertRaisesRegex(ValueError, why):
                    bundle.complete_baseline(bad_before, bad_after, expected, path)
