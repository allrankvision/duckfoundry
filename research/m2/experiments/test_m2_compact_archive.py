"""Exercise the actual threaded offline owner twice, in fresh import namespaces."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from m2_compact_archive import Observer, review


def generate(folder, inline=True):
    from test_m2_startup_query import compile_probe, run_owner

    folder.mkdir()
    observer = Observer(inline=inline)
    run_owner(compile_probe(folder, True), folder, True, compact=observer)
    data = observer.freeze()
    (folder / "compact.bin").write_bytes(data)
    external = json.loads((folder / "external.json").read_bytes())
    external["inline"] = inline
    external["compact_sha256"] = hashlib.sha256(data).hexdigest()
    (folder / "bound.json").write_text(json.dumps(external))


class BoundTests(unittest.TestCase):
    def test_two_trials(self):
        with tempfile.TemporaryDirectory() as name:
            a, b = [Path(name) / k for k in ("a", "b")]
            legacy = Path(name) / "legacy"
            for folder in (legacy, a, b):
                subprocess.run(
                    [sys.executable, "-B", __file__, str(folder)]
                    + (["--legacy"] if folder == legacy else []),
                    check=True,
                    timeout=45,
                )
                x = json.loads((folder / "bound.json").read_bytes())
                p = (folder / "preflight.bin").read_bytes()
                raw = (folder / "compact.bin").read_bytes()
                result = review(folder, x, p, raw)
                for r in result["matched"]:
                    self.assertEqual("encode_ns" in r, folder != legacy)
                    self.assertEqual("pre_notify_ns" in r, folder == legacy)
                self.assertEqual(result["source_after_window"], [23, 24])
                self.assertEqual(
                    [r["overwritten"] for r in result["matched"]], [True, False]
                )
                self.assertFalse(result["eligible_for_acceptance"])
            old = (a / "compact.bin").read_bytes()
            self.assertEqual(old[20:36], raw[20:36])
            self.assertNotEqual(old[4:20], raw[4:20])
            for mixed in (
                old,
                raw[:36] + old[36:],
                raw[:-37],
                b"M2N1" + raw[4:],
                raw[:40] + bytes(4) + raw[44:],
            ):
                with self.assertRaises(ValueError):
                    review(
                        b,
                        x | {"compact_sha256": hashlib.sha256(mixed).hexdigest()},
                        p,
                        mixed,
                    )
            with self.assertRaises(ValueError):
                review(b, x, (a / "preflight.bin").read_bytes(), raw)
            with self.assertRaises(ValueError):
                review(b, x | {"boot": "different"}, p, raw)
            with self.assertRaises(ValueError):
                review(a, x, p, raw)


if __name__ == "__main__":
    generate(Path(sys.argv[1]), "--legacy" not in sys.argv)
