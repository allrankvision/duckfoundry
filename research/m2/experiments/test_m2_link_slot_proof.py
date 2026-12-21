"""Synthetic M2H1 + M2C1 counterexamples using the original binary decoders."""
import unittest

import m2_link_slot_proof as proof

host, consume = proof.host, proof.consume


def fixture(kind, *, base=0):
    def clock(tick):
        return (base + 10000 * (tick - 3000)) & consume.MASK

    def sample(tick):
        return clock(tick) + (50 if kind == "future" and tick == 3002 else 200)

    raw = host.HEAD.pack(b"M2H1", host.ROW.size, 6, 0)
    for i in range(3):
        src = 3000 + 2*i
        ns = 100_000_000 + i*20_000_000
        for tx in (0, 1):
            t = ns + 1000*tx
            gate = t - 6_000_000 if i and tx else 0
            raw += host.ROW.pack(2*i+tx+1, host.TX if tx else host.RX,
                                 host.SENT if tx else host.PUBLISHED, 1, src,
                                 sample(src), 2678+i if tx else 0, 0,
                                 *([t]*8), ns, gate)
    writes, takes = [], []
    event = 0
    for tick in range(3000, 3064):
        ids = {3001: [2678], 3005: [2680]}.get(tick, [])
        if kind == "covered" and tick == 3005:
            ids = [2679, 2680]
        if kind == "late" and tick == 3006:
            ids = [2679]
        if kind == "future" and tick == 3002:
            ids = [2679]
        start = clock(tick)
        for cmd in ids:
            event += 1
            # Late and covered 2679 have identical rx_us at the 3005 lock.
            stamp = clock(3005 if kind == "late" and cmd == 2679 else tick) + 100
            writes.extend([event, cmd, sample(3000+2*(cmd-2678)),
                           stamp, stamp, stamp, 1, 0])
        event += 1
        takes.extend([event, tick, start, start+50, start+100, len(ids),
                      event-1 if ids else 0, ids[-1] if ids else 0,
                      start+110 if ids else 0, 7 if ids else 4, 1])
    return raw, [*consume.SIGNATURE, len(writes)//8, 64, 0, 0, event, *writes, *takes]


class ProofTest(unittest.TestCase):
    def test_equal_jump_and_stamp_different_lock_order(self):
        for kind, expected in (("covered", "overwritten_in_jump_batch"),
                               ("late", "late_after_jump_pick"),
                               ("missing", "no_matching_write_in_window")):
            with self.subTest(kind=kind):
                report = proof.assess(*fixture(kind))
                case, = report["jumps"]
                self.assertEqual((case["skipped"], case["tick"], case["finding"]),
                                 (2679, 3005, expected))
                self.assertEqual(len(report["overwritten"]), int(kind == "covered"))

    def test_wrap(self):
        result = proof.assess(*fixture("covered", base=2**32 - 25000))
        self.assertEqual(result["overwritten"][0]["replaced_by"], 2680)

    def test_valid_key_impossible_time(self):
        raw, page = fixture("future")
        # Keep source sample before callback but in its own pick batch.
        with self.assertRaisesRegex(ValueError, "M2C1 source chronology"):
            proof.assess(raw, page)

    def test_overwritten_source_clock(self):
        # Preserve the join keys but move the overwritten source outside
        # its own tick, or the callback entry before that sample.
        for stamp, entry in ((20099, 50100), (30001, 50100), (20200, 20199)):
            with self.subTest(stamp=stamp, entry=entry):
                raw, page = fixture("covered")
                rows = list(host.decode(raw))
                for i in (2, 3):
                    rows[i] = rows[i]._replace(sample_us=stamp)
                raw = raw[:host.HEAD.size] + b"".join(host.ROW.pack(*r) for r in rows)
                page[20:22] = [stamp, entry]
                with self.assertRaisesRegex(ValueError, "M2C1 source chronology"):
                    consume.correlate(raw, page)

    def test_page_loss_and_identity(self):
        for index in (7, 12):
            raw, page = fixture("covered")
            page[index] += 1
            with self.assertRaises(ValueError):
                proof.assess(raw, page)

    def test_late_ring_cannot_identify_replacement(self):
        r = proof.incident.Tick(5955, 0, 10, 12, 13, 14, 15, 2, 2680, 5, 9,
                                2678, 1, 2, 7, 0, 0, 0)
        result = proof.ring_summary([r])["events"][0]
        self.assertTrue(result["skipped_one"])
        self.assertEqual(result["overwritten_count"], 1)
        self.assertIsNone(result["overwritten_ids"])


if __name__ == "__main__":
    unittest.main()
