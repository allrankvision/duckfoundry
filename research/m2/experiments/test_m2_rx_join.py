"""One synthetic, paged X1 capture. No wire or physical ACK times are inferred."""
import struct
import unittest

import m2_rx_join as join
from test_m2_incident import words as incident_words

MASK = 0xffffffff
TARGET = 157155
BOOT = bytes(range(16))
REQUEST = b"M2Q1" + BOOT
RAW = REQUEST * 2 + join.rx.STAMP + BOOT + bytes(92)
NONCE = BOOT[::-1]
_, TAG = join.rx.identity(RAW, NONCE)
ARGS = dict(binding=b"M2I2" + TAG + join.rx.STAMP + BOOT, preflight=RAW,
            nonce=NONCE, session=0, reconnects=0, link_ids=[12, 13])


def fixture(shift=0):
    # Two refusals, a single ACK freeing only 256 of 262 required bytes.
    stamp = lambda t: (t + shift) & MASK
    ring = incident_words()
    stages = [0x4d325231, TARGET-1, TARGET, TARGET+1, 183000, 8, *struct.unpack("<4I", BOOT)]
    page = [join.rx.MAGIC, *stages[1:]]
    for i in range(40):
        k = 8 + 18*i
        for field in (1, 2, 3, 4, 5, 6, 12, 13) + ((9, 10) if i%2 else ()):
            ring[k+field] = stamp(ring[k+field])
    for i in range(3):
        t = 270000 + i*10000
        stages.extend(stamp(t+n) for n in (2, 2, 3, 3, 3, 4, 1, 4, 4, 5))
        page.extend([stamp(t+10), (10, 11, 13)[i], 3, stamp(t-2), stamp(t-1), stamp(t),
                     100 + i*16, stamp(t), 0, 0])
    cmd = [0x4d324331,64,8,64,11,0,64,0,0,64]
    for i in range(64):
        t = stamp(100+i*10)
        cmd.extend([i+1,3000+i,t,t,t,0,0,0,0,0,0])
    marker = [0x4d324231, *struct.unpack("<4I", TAG), 0, 0, stamp(0), 2999,
              2, 1000000, 1000000, 0, 0]
    ids = [0x4d324c31, 2, 0, 12, 13, 0, *stages[6:10]]
    geometry = 4 << 16 | 256
    rt = [0x4d325131] + [0]*141
    rt[8:18] = [geometry,0,3600,1,1,1,0,1,1,0]
    rt[78:82] = rt[126:130] = [TARGET,0x3030200,256 << 16,3600 << 16 | 262]
    window = [0x4d325731,96,18,2,2,2,0,0]
    gates = [0x4d324732,11,96,2,*stages[6:10]]
    for i in range(2):
        t = 280100+i*1500
        tag = 0x30100 + i*256
        window.extend([TARGET,tag,0,stamp(t),stamp(t+10),0,stamp(t+5),
                       262 << 16 | i*256,geometry,0x03040404-i*257,
                       40+i,100+i,20+i,99+i,2,80,0,30])
        gates.extend([TARGET,tag,stamp(280100),stamp(280000+i*900),
                      11+i*3400,1499 if not i else 0,518 if not i else 513,
                      12,13,24,24])
    return {135:rt,277:window,2013:cmd,3239:marker,3253:ring,4202:gates,
            5306:stages,5346:ids,5356:page}


def read(data, change=None):
    seen = set()
    def span(start, n):
        base = max(k for k in data if k <= start)
        words = data[base][start-base:start-base+n]
        if start == change and start in seen:
            words[-1] ^= 1
        seen.add(start)
        return words
    span.tag = TAG
    return join.read_frozen(span, **ARGS)


class Joined(unittest.TestCase):
    def test_order_and_wrap(self):
        for shift in (0, -280900, -280010, -280000):
            result = read(fixture(shift))
            self.assertFalse(result["hardware_clearance"])
            self.assertEqual((result["seq"], result["check_to_send_us"]), (TARGET,95))
            a,b = result["attempts"]
            self.assertEqual((a["ack_vs_rx_sample"],b["ack_vs_rx_sample"]), ("before","after"))
            self.assertEqual((b["advanced_segments"],b["writable"],b["reason"]), (1,256,3))

    def test_ack_requires_completed_read_before_writer(self):
        for shift in (0, -280910):
            def stamp(t):
                return (t + shift) & MASK
            data = fixture(shift)
            page = data[5356]
            # The only read after sampling ends after the retry already took the lock.
            page[31] = 12
            with self.assertRaisesRegex(ValueError, "only receive"):
                read(data)
            # One completion encompassing the ACK is sufficient, including a wrap.
            page[33:38] = [stamp(280850), stamp(280870), stamp(280930), 132, stamp(280930)]
            self.assertEqual(read(data)["attempts"][1]["advanced_segments"], 1)
            page[34] = stamp(280901)
            with self.assertRaises(ValueError):
                read(data)
            # Multiple completions, but no progress in received bytes.
            page[31] = 13
            page[36:38] = page[26:28]
            with self.assertRaisesRegex(ValueError, "without completed"):
                read(data)
            page[30:] = [0] * 10
            self.assertEqual(read(data)["rx"][-1]["phase"], "unknown")

    def test_receive_exclusion(self):
        for shift in (0, -280910, -281605):
            for count, start, lock, end, last, error in [
                (1, 280850, 280870, 280930, 280920, "split completion"),
                (2, 289998, 289999, 290000, 281606, "only nonempty"),
                (2, 289998, 289999, 290000, 281604, None),
                (2, 281600, 281604, 290000, 290000, "inside receive"),
                (2, 281600, 281605, 290000, 290000, None),
                (3, 289998, 289999, 290000, 281606, None),
            ]:
                with self.subTest(shift=shift, count=count, lock=lock, last=last):
                    data = fixture(shift)
                    page = data[5356]
                    page[31] = 11 + count
                    page[33:36] = [(t + shift) & MASK for t in (start, lock, end)]
                    page[37] = (last + shift) & MASK
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            read(data)
                    else:
                        self.assertEqual(read(data)["attempts"][1]["advanced_segments"], 1)

    def test_unknown(self):
        data = fixture()
        data[4202][11] = 280010
        self.assertEqual(read(data)["attempts"][0]["ack_vs_rx_sample"], "same_us")
        data[5356][20:30] = [0]*10
        self.assertEqual([a["ack_vs_rx_sample"] for a in read(data)["attempts"]], ["unknown"]*2)
        group = [{"index":i,"reason":2,"outcome":"again","start_us":i,
                  "returned_us":i,"snapshot":None} for i in (1,2)]
        self.assertIsNone(join.timeline(group)[1]["advanced_segments"])

    def test_mixed_copies(self):
        for offset in fixture():
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                read(fixture(), change=offset)

    def test_invalid_clock_and_identity(self):
        for block,index,value in [(5356,20,280105),(4202,11,280106),(4202,4,0),
                                  (5346,3,45),(5306,2,9),(3239,6,1),(5356,28,1)]:
            data = fixture()
            data[block][index] = value
            with self.subTest(block=block), self.assertRaises(ValueError):
                read(data)

    def test_real_paging_and_no_clock_substitution(self):
        import uuid
        from m2_page_reader import Pages, HEADER, BODY
        data = fixture()
        def call(start, request):
            _, tag, _, offset, count = HEADER.unpack(request)
            self.assertEqual((start, tag), (offset, TAG))
            base = max(k for k in data if k <= start)
            words = data[base][start-base:start-base+count]
            self.assertEqual(len(words), count)
            return request + BODY.pack(*words, *([0]*(40-count)))
        span = Pages(uuid.UUID(bytes=TAG), call)
        # Only millis() ACK progress and MCU-local micros() timestamps are recorded.
        # Vary the millis() origin without changing event order.
        a = join.read_frozen(span, **ARGS)
        for index in (21, 39):
            data[277][index] += 100000
        b = join.read_frozen(span, **ARGS)
        self.assertEqual(a, b)
        self.assertTrue(all(r["ack_vs_attempt_start"] == "before" for r in b["attempts"]))

    def test_only_credit_recovers(self):
        import m2_stream_review as stream
        from pathlib import Path
        base = Path(__file__).resolve().parents[1] / "runs/m2-goal-p0segments-20261221/combined"
        if not base.exists():
            self.skipTest("requires G2 simulation")
        for label, expected in (("1000000-router", (0,7,1024)),
                                ("1000000-ackwrite", (2,0,512)),
                                ("2000000-ackwrite", (4,1,1024))):
            data = {}
            stream.review(base / label, inputs=data)
            group = next(g for g in join.primary(data["segment_rows"]) if g[0]["seq"] == 3039)
            end = join.timeline(group)[-1]
            self.assertEqual(end["reason"], 0)
            self.assertEqual(end["required_bytes"], 262)
            self.assertEqual(end["ack_vs_rx_sample"], "unknown")
            self.assertEqual((end["advanced_segments"], end["credit_delta"], end["writable"]), expected)

    def test_unfinished_read_and_inconsistent_completion(self):
        data = fixture()
        data[4202][11] = 280004
        # The last recorded nonempty cycle ended at 280000, sample at 280010.
        with self.assertRaisesRegex(ValueError, "outside receive"):
            read(data)
        # A partially processed cycle holds the transport lock across the ACK.
        data[5356][21:25] = [12, 2, 280001, 280003]
        data[5356][31] = 14
        result = read(data)
        self.assertTrue(result["attempts"][0]["ack_in_active_read"])
        data[5356][24] = 280005
        with self.assertRaisesRegex(ValueError, "outside receive"):
            read(data)
