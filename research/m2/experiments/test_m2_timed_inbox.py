import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_timed_inbox as timed
from test_m2_tick_replay import trial


class TimedInbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / "timed"
        cls.serial = Path(tmp.name) / "serial"
        timed.build(cls.exe)
        timed.replay.build(cls.serial)

    def test_arrival_before_publication(self):
        data = subprocess.check_output([self.exe, "--arrival"], text=True, timeout=10)
        rows = [list(map(int, line.split())) for line in data.splitlines()]
        expected = [
            [base, done, pause, kind]
            for base in (0, 2**32 - 12000)
            for done in (0, 1)
            for pause in (1, 2, 3)
            for kind in range(6)
        ]
        self.assertEqual([row[:4] for row in rows], expected)
        for base, done, pause, kind, reads, ok, stopped, sent, edge, active, cmd in rows:
            with self.subTest(base=base, done=done, pause=pause, kind=kind):
                if kind:
                    self.assertEqual([ok, stopped, sent, active, cmd], [0, 1, 0, 0, 0])
                    self.assertEqual(edge, base + 20001 if done or pause > 1 else 0)
                    self.assertEqual(reads, 1 if pause == 1 else 3)
                else:
                    self.assertEqual([ok, stopped, active, cmd], [1, 0, 1, 2])
                    self.assertEqual(sent, base + 30001 if done else 1)
                    self.assertEqual(edge, base + (30001 if done else 20001))
                    self.assertEqual(reads, (3 if pause == 1 else 4) + done)

    def test_last_check_still_obeys_old_edge(self):
        data = subprocess.check_output([self.exe, "--recheck"], text=True, timeout=10)
        rows = [list(map(int, line.split())) for line in data.splitlines()]
        # Before, at expiry, independent expiry, reversal, unhealthy,
        # reconnect, revoke, another publication, sample preceding arrival.
        facts = [0, 1, 1, 8, 8, 8, 4, 16, 8]
        self.assertEqual(
            [row[:3] for row in rows],
            [[b, d, e] for b in (0, 2**32 - 10002) for d in (0, 1) for e in range(9)],
        )
        for base, done, event, *observed in rows:
            with self.subTest(base=base, done=done, event=event):
                ok = event == 0
                output = (base + 30001 if done else 1) if ok else 0
                edge = base + (30001 if done and ok else 20001)
                self.assertEqual(observed, [4 + int(done and ok), ok, output, not ok, edge, facts[event]])

    def test_mint_boundary(self):
        data = subprocess.check_output(
            [self.exe, "--offers"], input="4294967290 10000\n100000 20000\n",
            text=True, timeout=10,
        )
        rows = [list(map(int, line.split())) for line in data.splitlines()]
        self.assertEqual(len(rows), 72)
        for index, row in enumerate(rows):
            mode = index % 12
            # A transient lost between identical samples needs explicit revoke.
            allowed = mode in (0, 1, 11)
            self.assertEqual(row, [mode, 2, allowed, allowed, not allowed, allowed])

    def test_stalled_control_and_revoke(self):
        self.assertEqual(
            subprocess.check_output([self.exe, "--test"], text=True, timeout=10),
            "18 paused controls, 6 withdrawals, 5 clock checks passed\n",
        )

    def test_pause_with_no_timer(self):
        for mode in ("--resume", "--post", "--post-alarm"):
            output = subprocess.check_output([self.exe, mode], text=True, timeout=10)
            rows = [list(map(int, line.split())) for line in output.splitlines()]
            self.assertEqual([r[:5] for r in rows], [
                [base, turn, pending, pause, late]
                for base in (0, 2**32-15000, 2**33+17)
                for turn in (0, 1) for pending in (0, 1)
                for pause in (range(1, 4+pending) if mode == "--resume" else [4+pending])
                for late in (-1, 0, 1, 9000, 10000, 20001)
            ])
            for base, turn, pending, pause, late, reads, *observed in rows:
                with self.subTest(mode=mode, base=base, turn=turn, pending=pending,
                                  pause=pause, late=late):
                    committed = late < 0 or mode == "--post"
                    live = committed and late < 10000
                    fill = live and 10000 - late > 1130
                    if committed:
                        self.assertEqual(reads, 4 + pending)
                    self.assertEqual(observed, [
                        committed, (30001+turn*10000) if committed else 0,
                        not committed, live, live, live, fill, not fill,
                    ])

    def test_witness_is_required_before_next_output(self):
        for mode in ("--witness", "--silent"):
            output = subprocess.check_output([self.exe, mode], text=True, timeout=10)
            rows = [list(map(int, line.split())) for line in output.splitlines()]
            self.assertEqual(len(rows), 72)
            for base, turn, pending, pause, late, reads, *observed in rows:
                with self.subTest(mode=mode, base=base, turn=turn, pending=pending, late=late):
                    self.assertEqual(pause, 4+pending)
                    self.assertEqual(reads, pause)
                    allowed = mode == "--witness" and late < 0
                    self.assertEqual(observed, [
                        1, 20001 + turn*10000, 0, late < 0,
                        allowed, allowed, allowed, not allowed,
                    ])

    def test_irq_samples_old_edge_during_extension(self):
        text = subprocess.check_output([self.exe, "--irq-renewal"], text=True, timeout=10)
        rows = [list(map(int, line.split())) for line in text.splitlines()]
        self.assertEqual([row[:4] for row in rows], [
            [base, turn, pause, cycles]
            for base in (0, 2**32-15000, 2**33+17)
            for turn in (0, 1) for pause in (1, 2, 3)
            for cycles in (-160, -1, 0, 1, 160, 1440000)
        ])
        for base, turn, pause, cycles, *observed in rows:
            with self.subTest(base=base, turn=turn, pause=pause, cycles=cycles):
                old = 20001 + turn*10000
                due = cycles >= 0
                self.assertEqual(observed, [
                    old, due, not due, 0 if due else old+10000, due,
                    old if due else 0, 3 if due else 0, due,
                ])

    def test_renewal_is_provisional_through_final_sample(self):
        data = subprocess.check_output(
            [self.exe, "--renewal"], text=True, timeout=10,
        )
        rows = [list(map(int, line.split())) for line in data.splitlines()]
        self.assertEqual(len({tuple(row[:4]) for row in rows}), 72)
        for base, turn, pause, late, *observed in rows:
            with self.subTest(base=base, turn=turn, pause=pause, late=late):
                valid = late < 0
                prior = 20001 + 10000 * turn
                self.assertEqual(observed, [
                    prior, valid, not valid, valid, prior + 10000 if valid else 0,
                    not valid, not valid,
                ])

    def test_simultaneous_facts(self):
        base = 2**32 - 40000
        for offset in [-1, 0, 1]:
            rows = []
            for start, pick, sample, check, rx, cmd, frame, source in trial(base):
                batch = [(rx, cmd, frame, source)] if cmd else []
                rows.append((start, pick, sample, check, batch))
            pts = rows[6][-1]
            pts.append((base + 75000 + offset, 3, 3006, (base + 70000) & 0xFFFFFFFF))
            rows[6] = (base + 75002, base + 75002, base + 75002, base + 75002, pts)
            r = timed.compare(self.serial, self.exe, base, rows)
            for mode in ["arrivals", "alarm"]:
                self.assertEqual(r[mode]["facts"] & 3, 2 if offset < 0 else 3)
            self.assertEqual(r["alarm"]["when"], base + 75000 + min(offset, 0))
            self.assertEqual(r["arrivals"]["when"], base + 75000 + offset)
            self.assertFalse(r["hardware_clearance"])

    def test_expired_without_traffic(self):
        base = 200
        rows = []
        for start, pick, sample, check, rx, cmd, frame, source in trial(base):
            batch = [(rx, cmd, frame, source)] if cmd == 1 else []
            rows.append((start, pick, sample, check, batch))
        r = timed.compare(self.serial, self.exe, base, rows)
        self.assertEqual(r["alarm"]["when"], base + 75000)
        self.assertEqual(r["arrivals"]["when"], base + 80000)
