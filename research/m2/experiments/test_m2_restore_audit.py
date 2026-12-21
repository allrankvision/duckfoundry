"""Synthetic byte maps only. No device access or filesystem rollback."""

import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from m2_restore_audit import apply_prefix, backup, recovery_order, rehearse, sha, tree


def pack(names):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for key in names:
            member = tarfile.TarInfo(key)
            if key == "link":
                member.type = tarfile.SYMTYPE
                member.linkname = "a"
                t.addfile(member)
            else:
                member.size = 1
                t.addfile(member, io.BytesIO(b"x"))
    return out.getvalue()


class Recovery(unittest.TestCase):
    def test_explicit_absence_and_parent_checks(self):
        from m2_restore_audit import check_inventory, inventory

        with self.assertRaises(ValueError):
            inventory({"a": "x"}, {"a": "y"}, [])
        with self.assertRaises(ValueError):
            inventory({}, {"a": "x"}, ["a"])
        expected = inventory({"a": "x"}, {"a": "x"}, ["b"])
        file = {"kind": "regular", "links": 1, "sha256": "x", "parents_verified": True}
        missing = {"kind": "absent", "parents_verified": True}
        good = {"a": file, "b": missing}
        check_inventory(expected, good)
        for wrong in (
            {"a": file},
            dict(good, b=file),
            dict(good, b=None),
            dict(good, b={"kind": "unknown"}),
            dict(good, a=dict(file, links=True)),
            dict(good, a=dict(file, links=2)),
            dict(good, a=dict(file, kind="symlink")),
            dict(good, b=dict(missing, parents_verified=False)),
            dict(good, a=dict(file, sha256="z")),
        ):
            with self.assertRaises(ValueError):
                check_inventory(expected, wrong)

    def test_archive_exact_set(self):
        ref = {"a": sha(b"x")}
        self.assertEqual(backup(pack(["./a"]), ref), {"a": b"x"})
        for paths in ([], ["a", "a"], ["a", "./a"], ["a", "../z"], ["b"]):
            with self.assertRaises(ValueError):
                backup(pack(paths), ref)
        with self.assertRaises(ValueError):
            backup(pack(["link"]), {"link": sha(b"x")})
        with self.assertRaises(ValueError):
            backup(pack(["a"]), {"a": sha(b"y")})

    def test_sketch_link_or_drift(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "a").write_bytes(b"x")
            with self.assertRaisesRegex(ValueError, "contents"):
                tree(root, "wrong")
            (root / "b").symlink_to("a")
            with self.assertRaisesRegex(ValueError, "linked"):
                tree(root, "wrong")

    def test_partial_add_replace_revert(self):
        before = {"a": b"x", "keep": b"y"}
        after = {**before, "a": b"z", "added": b"new"}
        self.assertEqual(rehearse(before, after), 6)
        order = recovery_order(before, after, after)
        self.assertEqual(apply_prefix(before, after, order, len(order)), before)
        self.assertEqual(recovery_order(before, after, before), [])
        for state in (
            {"a": b"x"},
            dict(after, added=b"other"),
            dict(before, a=b"?"),
            dict(after, extra=b""),
            dict(after, keep=None),
        ):
            with self.assertRaises(ValueError):
                recovery_order(before, after, state)
