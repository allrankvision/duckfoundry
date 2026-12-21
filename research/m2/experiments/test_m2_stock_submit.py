import unittest
from pathlib import Path

if __package__:
    from .m2_stock_submit import MOD, archive, review
else:
    from m2_stock_submit import MOD, archive, review


def fixture(late=False):
    events = []

    def add(kind, us, **fields):
        events.append(dict(kind=kind, ns=us * 1000, epoch=0, **fields))

    def feedback(i):
        sample = (i * 10000 - 15000) % MOD
        add(
            "feedback",
            i * 10000 + 1000,
            seq=i,
            sample_us=sample,
            imu_us=sample,
            enabled=False,
            imu_ok=True,
            mask=32767,
            servo_errors=[0] * 15,
            watchdog=False,
            command_seq=0 if i < 2 else 1 if i < 39 else 2,
        )

    def dispatch(i, cycle):
        us = i * 10000
        add("tick", us + 2000, cycle=cycle, mode="shadow")
        add("inference", us + 3000, cycle=cycle, source_seq=i)
        add(
            "submit",
            us + 3100,
            cycle=cycle,
            source_seq=i,
            command_seq=cycle,
            command_mode=0,
        )

    for i in range(40):
        feedback(i)
        if i == 1:
            dispatch(i, 1)
        if i == (38 if late else 3):
            dispatch(i, 2)
    return {"schema": 1, "session": "offline", "cycle": 2, "events": events}


class TestSubmit(unittest.TestCase):
    def test_same_echo_distinct_causes(self):
        late = review(fixture(True), 1)["widest_gap"]
        slow = review(fixture(), 1)["widest_gap"]
        self.assertEqual(late["slot_write_gap_us"], slow["slot_write_gap_us"])
        self.assertGreater(late["notify_gap_us"][0], 369000)
        self.assertLess(late["notify_to_slot_change_us"][0], 0)
        self.assertGreater(late["notify_to_slot_change_us"][1], 0)
        self.assertGreater(slow["notify_to_slot_change_us"][0], 326000)
        self.assertGreater(
            review(fixture(), 10)["widest_gap"]["notify_to_slot_change_us"][0], 294000
        )

    def test_lock_order(self):
        data = fixture()
        events = data["events"]
        feedback = events.pop(5)
        feedback["command_seq"] = 0
        feedback["ns"] = 21000000
        events.insert(3, feedback)
        events[4]["ns"] = 20998000
        events[5]["ns"] = 21100000
        self.assertEqual(review(data, 1)["reordered_inference"], 1)

    def test_reject_mismatch(self):
        for i, key, value in [
            (4, "command_mode", 1),
            (4, "source_seq", 2),
            (5, "epoch", 1),
            (5, "enabled", True),
            (6, "seq", 7),
            (9, "command_seq", 3),
            (2, "mode", "hold"),
        ]:
            with self.subTest(key=key):
                data = fixture()
                data["events"][i][key] = value
                with self.assertRaises(ValueError):
                    review(data, 1)

    def test_local_archive(self):
        root = Path(__file__).resolve().parents[1] / "runs/m2-dynamic-20261217"
        if not (root / "baseline/trace.json").exists():
            self.skipTest("local archive")
        for result in archive(root):
            self.assertEqual(result["pairs"], 1192)
            self.assertEqual(result["widest_gap"]["notify_gap_us"], [53619, 59799])
            self.assertEqual(result["possible_75ms"], 0)
            self.assertEqual(result["unseen_tail"], 1)
