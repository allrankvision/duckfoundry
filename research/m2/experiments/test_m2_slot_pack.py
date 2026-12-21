"""No device operations. Rebuild from local archives and reject profile mixing."""

import json
import tempfile
import unittest
from pathlib import Path

import m2_bundle_rehearsal as bundle
import m2_refusal_preflight as preflight
import m2_restore_audit as audit
import m2_slot_compact
import m2_stock_match as stock
import verify_m2_packed_owner as owner
import verify_m2_slot_lease as combined

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "runs/m2-controller-20261219-p0-rt02/probe01"


class Profiles(unittest.TestCase):
    def test_regenerated_source(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "sketch"
            stamp, digest = m2_slot_compact.stage(TRIAL / "sketch", dest)
            self.assertEqual(
                (stamp, digest),
                (bundle.source_id(True, "slot").decode(), audit.SLOT_TREE),
            )
            self.assertNotEqual(audit.SLOT_IMAGE, audit.FIRST_IMAGE)
            with self.assertRaisesRegex(ValueError, "unrecognized sketch"):
                audit.tree(dest, audit.FIRST_TREE)
            old = ROOT / "runs/m2-goal-first-budget-20261221/sketch"
            with self.assertRaisesRegex(ValueError, "unrecognized sketch"):
                audit.tree(old, audit.SLOT_TREE)

    def test_inventory_scope(self):
        self.assertEqual(
            len(
                {
                    stock.inventory_pin(True, "first"),
                    stock.inventory_pin(True, "slot"),
                    stock.inventory_pin(True, "slot", include_lease=True),
                }
            ),
            3,
        )
        for pin in (stock.inventory_pin, bundle.source_id, audit.candidate_pins):
            with self.assertRaises(ValueError):
                pin(False, "slot")
        for mode, flag in (("first", True), ("slot", 1), (True, True)):
            with self.assertRaises(ValueError):
                stock.inventory_pin(True, mode, include_lease=flag)
        with self.assertRaises(ValueError):
            combined.pair({}, {}, {"regular": {}, "absent": []})

    def test_no_conclusions_from_partial_windows(self):
        result = {"hardware_clearance": False, "status": "incomplete", "pages": 16}
        owner.check_slot("rewrite", result)
        for bad in (
            {"detail": {}},
            {"hardware_clearance": True},
            {"pages": 17},
            {"status": "collected"},
        ):
            with self.assertRaises(ValueError):
                owner.check_slot("rewrite", result | bad)

    def test_manifest_extensions_and_rollback(self):
        raw = (TRIAL / "transaction.json").read_bytes()
        self.assertEqual(audit.sha(raw), audit.TRANSACTION)
        tx = json.loads(raw)
        patch = audit.backup(
            (TRIAL / "bench-files.tar.gz").read_bytes(),
            {k: tx["after"][k] for k in tx["names"]},
        )
        host = bundle.host_files(patch, tx, segments=True, with_stages="slot")
        j2 = bundle.host_files(patch, tx, segments=True, with_stages="first")
        names = {
            "m2_slot_" + k + ".py" for k in ("drain", "profile", "reader", "match")
        }
        self.assertEqual(host.keys() - j2.keys(), names)
        self.assertEqual(j2.keys() - host.keys(), set())
        self.assertNotIn("m2_slot_fixture.py", host)
        self.assertNotIn("motion_access.py", host)
        before = {combined.CHANGE: b"stock"}
        after = {combined.CHANGE: b"light"} | {k: host[k] for k in names}
        self.assertEqual(audit.rehearse(before, after), 21)
        with self.assertRaisesRegex(ValueError, "foreign content"):
            audit.recovery_order(before, after, after | {combined.CHANGE: b"other"})

    def test_no_old_preflight_equivalence(self):
        path = ROOT / "runs/m2-goal-app-identity-20261221/final/bundle.log"
        earlier = preflight.manifest(path.read_text())
        self.assertEqual(preflight.verify(earlier)[0], "M2J2")
        with self.assertRaisesRegex(ValueError, "unrecognized release inventory"):
            stock.release(ROOT, earlier, segments=True, with_stages="slot")
        extra = [
            "python/m2_slot_" + n + ".py"
            for n in ("drain", "profile", "reader", "match")
        ]
        extra += ["sketch/m2_slot_compact.h", "sketch/m2_slot_window.h"]
        for key in extra:
            partial = earlier | {
                "absent": sorted(earlier["absent"] + [k for k in extra if k != key])
            }
            with self.assertRaises(ValueError):
                preflight.verify(partial)
        c3 = earlier | {"absent": sorted(earlier["absent"] + extra)}
        self.assertEqual(preflight.verify(c3)[0], "M2C3")
        with self.assertRaisesRegex(ValueError, "unrecognized release inventory"):
            stock.release(
                ROOT, c3, segments=True, with_stages="slot", include_lease=True
            )
        originals = combined.lease.originals()
        regular = c3["regular"] | {
            "python/" + k: audit.sha(originals[k]) for k in combined.EXTRA
        }
        both = c3 | {"regular": regular}
        self.assertEqual(preflight.verify(both)[0], "M2C3+lease")
        for k in combined.EXTRA:
            subset = regular.copy()
            subset.pop("python/" + k)
            with self.assertRaises(ValueError):
                preflight.verify(both | {"regular": subset})
