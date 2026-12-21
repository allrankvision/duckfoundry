import unittest
import m2_pick_path as path


class PickPath(unittest.TestCase):
    def test_order(self):
        writes = {4: (123, 1, 2, 3), 5: (0, 4, 5, 6)}
        rx = [(30, 4, 123, 0), (31, 5, 0, 1)]
        a = path.Down(1000, 30010, 31000, 1, 98)
        b = path.Down(1500, 31001, 32000, 1, 98)
        self.assertEqual(
            path.pair(writes, rx, [a, path.Down(2, 3, 4, 2, 0), b]), {4: a, 5: b}
        )
        for rows, frames in (
            (rx, [a]),
            (rx, [a, a, b]),
            (rx, [b, a]),
            (rx[::-1], [a, b]),
            ([(30, 4, 122, 0), rx[1]], [a, b]),
        ):
            with self.assertRaises(ValueError):
                path.pair(writes, rows, frames)

    def test_submicrosecond_ambiguity(self):
        s = {"handler": "before", "returned": "before"}
        p = {
            "0": {"side": s},
            "down_enter_ns": -2,
            "rx_us": 1,
            "down_final_ns": [999, 2000],
        }
        self.assertEqual(path.classify(p, 0), "uncertain")
        p["down_final_ns"] = [1000, 2000]
        self.assertEqual(path.classify(p, 0), "pacer")
        p["down_enter_ns"] = 1000
        self.assertEqual(path.classify(p, 0), "before_pacer")
        p.update(down_enter_ns=-2000, down_final_ns=[-1000, -1])
        self.assertEqual(path.classify(p, 0), "peer")
        s.update(handler="after", submit="unknown", returned="after")
        self.assertEqual(path.classify(p, 0), "submit_uncertain")
        s["submit"] = "before"
        self.assertEqual(path.classify(p, 0), "queue")

    def test_go_order(self):
        raw = b"returned,2,0,1,8,0,10,20,30,true\nreturned,1,1,2,8,98,35,40,45,true\nack_pause,0,11,19\n"
        self.assertEqual(path.ack_delay(raw, 1)["resume_to_write_ns"], 21)
        with self.assertRaises(ValueError):
            path.ack_delay(raw.replace(b"11,19", b"11,21"), 1)
