"""Opt-in local recorder. Compare the exported schema with legacy capture."""

import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

if __package__:
    from . import m2_dispatch_trace as dispatch
    from . import m2_shadow_review as review
    from . import m2_stream_buffer as buf
else:
    import m2_dispatch_trace as dispatch
    import m2_shadow_review as review
    import m2_stream_buffer as buf


class Recorder(unittest.TestCase):
    def test_names(self):
        rows = buf.Rows(2, "<IBQ", ("a", "b"))
        items = [(42, "b", 2**44), (99, "a", 0)]
        with self.assertRaises(KeyError):
            rows.append((1, "c", 0))
        for item in items:
            rows.append(item)
        self.assertEqual(buf.export(rows), items)
        self.assertIs(buf.export(items), items)
        self.assertEqual(len(rows), 2)
        rows.append(items[0])
        with self.assertRaises(ValueError):
            rows.export()

    def test_raw(self):
        rows = buf.Rows(2, "<IIQQ")
        row = (3000, 2**32 - 1, 2**40, 2**41)
        rows.append(row)
        self.assertEqual(rows.export(), [row])
        with self.assertRaises(struct.error):
            rows.append((-1, 0, 0, 0))

    def test_unusable(self):
        for case in ("double", "missing", "rejected", "unknown", "reverse", "overrun"):
            with self.subTest(case=case), self.assertRaises(ValueError):
                table = buf.Submissions("main", 1)
                at = table.reserve(3000, 5, 123)
                if case != "missing":
                    table.start(at, 110 if case == "reverse" else 150)
                if case == "double":
                    table.start(at, 160)
                if case != "unknown":
                    table.complete(at, case != "rejected")
                if case == "overrun":
                    extra = table.reserve(3001, 6, 155)
                    table.start(extra, 156)
                    table.complete(extra, True)
                table.export()

    def test_before_and_after_return(self):
        for immediate in (True, False):
            for packed in (None, buf.Submissions("main", 2)):
                with self.subTest(immediate=immediate, packed=bool(packed)):
                    calls = []
                    delayed = []

                    def submit(handler, *args, immediate=immediate, delayed=delayed):
                        if immediate:
                            handler(*args)
                        else:
                            delayed.append((handler, args))
                        return True

                    dispatcher = SimpleNamespace(submit=submit)
                    bridge = SimpleNamespace(
                        _connection=SimpleNamespace(_dispatcher=dispatcher)
                    )
                    rows = dispatch.observe(bridge, "main", last=183361, packed=packed)

                    def accept(*args, calls=calls):
                        calls.append(args)

                    with patch.object(
                        dispatch.time, "monotonic_ns", side_effect=[1, 2, 3, 4]
                    ):
                        for method, msgid, seq in [
                            ("other", None, 3000),
                            ("main", 0, 3000),
                            ("main", None, 2999),
                            ("main", None, 3000),
                            ("main", None, 183361),
                            ("main", None, 183362),
                        ]:
                            self.assertTrue(
                                dispatcher.submit(
                                    accept,
                                    method,
                                    msgid,
                                    [struct.pack("<8xII", seq, 42)],
                                )
                            )
                        for fn, args in delayed:
                            fn(*args)
                    self.assertEqual(len(calls), 6)
                    self.assertEqual(
                        buf.export(rows),
                        [
                            ["main", 3000, 42, 1, 2 if immediate else 3, True],
                            ["main", 183361, 42, 3 if immediate else 2, 4, True],
                        ],
                    )

    def test_metadata(self):
        review.check_storage({"sustain": 1}, {})
        data = {"sustain": 1, "packed_frames": 9100, "handlers": [], "aux": []}
        shadow = {"packed_cycles": 4550, "observed": [], "compute": [], "warm": []}
        review.check_storage(data, shadow)
        for overrides, other in [
            ({"packed_frames": None}, {}),
            ({}, {"packed_cycles": None}),
            ({"packed_frames": 9101}, {}),
            ({}, {"packed_cycles": 4551}),
            ({"sustain": True}, {}),
            ({"aux": [0] * 9101}, {}),
            ({"handlers": [0] * 9101}, {}),
            *[({}, {k: [0] * 4551}) for k in ("observed", "warm", "compute")],
        ]:
            with self.assertRaises(ValueError):
                review.check_storage(data | overrides, shadow | other)


if __name__ == "__main__":
    unittest.main()
