import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import m2_periodic_owner as periodic


class Periodic(unittest.TestCase):
    def test_callback_tie_and_silence(self):
        first = 100
        rows = []
        for i in range(1, 65):
            now = first + 10000 * i
            batch = [(now - 1, 1, 2999, first)] if i == 1 else []
            if i > 8:
                batch = [(now - 1, i - 7, 2998 + i, now - 10000)]
            rows.append((now, now, now, now, batch))
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "probe"
            periodic.build(exe)
            records = list(
                periodic.sweep(exe, first, rows, first + 75000, first + 80000)
            )
        self.assertEqual([r["timer_first"] for r in records], [100, 100, 1, 0])
        self.assertEqual([r["max_us"] for r in records], [99, 4099, 5000, 5000])

    def test_missing_cause(self):
        with (
            patch(
                "m2_periodic_owner.subprocess.check_output",
                return_value="0 0 1 0 0 0 0",
            ),
            self.assertRaisesRegex(ValueError, "periodic trace"),
        ):
            list(periodic.sweep(None, 100, [(1, 1, 1, 1, [])] * 64, 200, 300))
