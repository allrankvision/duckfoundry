import csv
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_retry_trace as trace
import verify_m2_window as window

ARCHIVE = (
    Path(__file__).resolve().parents[1]
    / "runs/m2-controller-20261219-p0-rt02/probe01/sketch"
)


class GateTest(unittest.TestCase):
    header = b"seq,channel,attempt,reason,pre_us,newer,same,result,post_us\n"
    events = (
        b"try,20,3000,0,1,0,4,0,4,0,0,0,0,3,262,25\n"
        b"try,45,3000,0,2,0,4,0,4,0,0,0,0,3,262,49\n"
    )
    rows = b"3000,0,1,3,5,0,1,again,25\n3000,0,2,3,29,0,1,budget,3400\n"

    def test_order(self):
        self.assertEqual(
            trace.review(self.events, self.header + self.rows),
            [(3000, 0, 1, "again"), (3000, 0, 2, "budget")],
        )
        for a, b in [
            (b"budget,3400", b"budget,3399"),
            (b"again,25", b"again,4"),
            (b"3000", b"3001"),
            (b"budget,3400", b"newer,3400"),
            (b"again,25", b"before,"),
            (b"budget,3400", b"again,3000"),
            (b"5,0,1", b"5,1,1"),
        ]:
            with self.subTest(b=b), self.assertRaises(ValueError):
                trace.review(self.events, self.header + self.rows.replace(a, b))
        for data in [self.header, self.header + self.rows * 2]:
            with self.assertRaises(ValueError):
                trace.review(self.events, data)

    @unittest.skipUnless(ARCHIVE.exists(), "requires archived rt02")
    def test_native_equivalence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sketch = root / "staged"
            window.stage(ARCHIVE, sketch)
            reference = window.build(sketch, root / "reference", True)
            measured = window.build(sketch, root / "measured", True, retry_trace=True)
            for case in window.CASES:
                with self.subTest(case=case):
                    path = root / (case + ".csv")
                    baseline = subprocess.check_output([reference, case], timeout=10)
                    result = subprocess.check_output([measured, case, path], timeout=10)
                    self.assertEqual(result, baseline)
                    with path.with_suffix(".csv.retry").open() as f:
                        rows = list(csv.DictReader(f))
                    if case in ("newer", "link_down", "main_3400", "bulk_4200"):
                        self.assertEqual(
                            rows[0]["result"],
                            {"newer": "newer", "link_down": "offline"}.get(
                                case, "budget"
                            ),
                        )
                        self.assertEqual(
                            rows[0]["post_us"],
                            {"main_3400": "3400", "bulk_4200": "4200"}.get(case, ""),
                        )
                    if case in ("main_3399", "bulk_4199", "recovery"):
                        self.assertEqual(rows[0]["result"], "again")
                    if case == "powered_flag":
                        self.assertFalse(rows)
                    if case == "bridge_lock":
                        self.assertEqual(rows[-1]["result"], "before")
