import unittest
from types import SimpleNamespace

from m2_ack_path import align
from m2_stream_review import pair_frames


class ReturnPath(unittest.TestCase):
    def setUp(self):
        self.files = {
            "pace.log": b"""epoch,1000000
wire,to_go,1000,1000,10000,12000,1,0,0,4,8
wire,to_go,15000,15000,20000,22000,1,1,0,4,9
wire,to_cpp,90000,90000,91000,99000,1,0,2,8,10
endbyte,98000,99000
""",
            "router.log": b"""ackcount,2,1
accepted,0,8,512000
accepted,1,9,522000
returned,1,0,2,8,10,523000,589000,594000,true
""",
            "mcu.csv.ack": b"applied_count,1,1000000\napplied,2,2,1150000\n",
        }

    def run_path(self, **kw):
        frames = pair_frames(self.files["pace.log"].decode().splitlines())
        attempts = [
            SimpleNamespace(
                seq=3000 + i,
                channel=0,
                start=t,
                acknowledged=0,
                sent=2,
                queued=4,
                index=1,
                reason=3,
            )
            for i, t in enumerate([3, 45, 93, 98, 103])
        ]
        return align(self.files, *frames, attempts, **kw)

    def test_cumulative_piggyback_and_clock_offset(self):
        p = self.run_path()
        self.assertEqual(
            [r["stage"] for r in p["waiting"]],
            ["upstream", "go_write", "on_return", "overlap", "peer"],
        )
        self.assertEqual([r["ack_through"] for r in p["segments"]], [2, 2])
        self.assertEqual(
            [r["go_accept_to_ack_ns"] for r in p["segments"]], [11000, 1000]
        )
        self.assertEqual(p["segments"][0]["peer_min_ns"], 51000)

    def test_split_then_combined_read(self):
        self.files["router.log"] += b"""draincount,2,2
ingress,1,511000,511500,511800,8
ingress,2,521000,521500,521800,14
drain,1,513000,1,3,5
drain,2,522900,2,14,0
"""
        rows = self.run_path()["segments"]
        self.assertEqual([r["go_accept_to_drain_ns"] for r in rows], [10900, 900])
        self.assertEqual(rows[0]["go_lock_wait_ns"], 300)
        blob = self.files["router.log"]
        for old, new in [
            (b"2,14,0", b"2,14,1"),
            (b"522900", b"523001"),
            (b"2,522900,2", b"2,522900,1"),
            (b"521500", b"521801"),
            (b"521800,14", b"521800,15"),
            (b"draincount,2,2", b"draincount,2,1"),
            (b"ingress,1", b"ingress,2"),
            (b"1,3,5", b"1,0,8"),
        ]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.files["router.log"] = blob.replace(old, new)
                self.run_path()

    def test_same_clock_read_and_pending_tail(self):
        self.files["router.log"] += b"""draincount,2,1
ingress,1,511000,511500,511800,8
ingress,2,521000,521500,521800,17
drain,1,523000,2,8,9
"""
        for key in ("router.log", "pace.log"):
            self.files[key] = self.files[key].replace(b"0,2,8,10", b"0,2,7,10")
        rows = self.run_path()["segments"]
        self.assertEqual(rows[0]["go_accept_to_drain_ns"], 11000)
        self.assertIsNone(rows[1]["go_accept_to_drain_ns"])

    def test_corruption(self):
        for key, a, b in [
            ("router.log", b"2,1\n", b"1,1\n"),
            ("router.log", b"true", b"false"),
            ("router.log", b"523000", b"519000"),
            ("router.log", b"589000", b"593000"),
            ("router.log", b"589000", b"600000"),
            ("router.log", b"1,9", b"0,9"),
            ("mcu.csv.ack", b"2,2,", b"2,1,"),
            ("mcu.csv.ack", b"1150000", b"1097000"),
            ("pace.log", b"endbyte,98000", b"endbyte,99999"),
        ]:
            with self.subTest(key=key, a=a, b=b):
                old = self.files[key]
                self.files[key] = old.replace(a, b)
                with self.assertRaises(ValueError):
                    self.run_path()
                self.files[key] = old
        with self.assertRaises(ValueError):
            self.run_path(pause_ms=65)
