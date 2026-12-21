import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_link_observe as candidate
import m2_link_reader as reader
from test_m2_disarm_timing import BASE, BOOT, HEADER, LIB, PRE, PRELUDE, TAG
from test_m2_window_reader import sample

POST = r"""
#include "m2_page_trace.h"
int main(){
 std::vector<uint8_t> request(32);
 assert(fread(request.data(),1,32,stdin)==32);
 for(int i=0;i<16;i++)m2boot::id[i]=i+1;
 auto empty=[&](){assert(m2page::read(request)==m2page::Reply{});};
 linkFrozen=detailFrozen=m2boot::ready=1;
 auto& log=m2identity::log();
 empty();
 for(unsigned i=0;i<4;i++){
    log={};
    log.observe(8,7,9);
    log.observe(i==1?10:8,i==2?10:7,i==3?10:9);
    log.observe(8,7,9);
    linkFrozen=0;empty();linkFrozen=1;
    detailFrozen=0;empty();detailFrozen=1;
    m2boot::ready=0;empty();m2boot::ready=1;
    m2bus::fail=true;empty();m2bus::fail=false;
    request[28]--;empty();request[28]++;
    request[24]++;empty();request[24]--;
    request[4]++;empty();request[4]--;
    auto page=m2page::read(request);
    assert(page==m2page::read(request));
    assert(fwrite(page.data(),1,page.size(),stdout)==page.size());
 }
}
"""


def marker(n):
    return [
        0x4D324231,
        *struct.unpack("<4I", TAG),
        8,
        2,
        0,
        2999,
        n,
        1000000,
        1000000,
        0,
        0,
    ]


class Connection(unittest.TestCase):
    def test_missing_lock_not_counted(self):
        raw, rt = sample()
        for i in (10, 13, 28, 46, 49):
            raw[i] = 8
        words = [reader.MAGIC, 2, 8, 7, 9, 0, *struct.unpack("<4I", BOOT)]
        args = {
            "startup": BOOT,
            "link_ids": (7, 9),
            "binding": b"M2I2" + TAG + reader.STAMP + BOOT,
            "session": 8,
            "reconnects": 2,
            "raw": raw,
            "rt": rt,
        }

        def check(n=2, other=words, **kw):
            stream = iter(
                [
                    (3239, marker(n)),
                    (reader.OFFSET, words),
                    (reader.OFFSET, other),
                    (3239, marker(n)),
                ]
            )

            def span(offset, count):
                start, data = next(stream)
                self.assertEqual((start, len(data)), (offset, count))
                return data

            span.tag = TAG
            return reader.read_frozen(span, **(args | kw))

        self.assertEqual(check()["decoded"]["lock_samples"], 2)
        for change in (
            {"n": 3},
            {"other": words[:-1] + [0]},
            {"link_ids": (9, 7)},
            {"session": 9},
            {"raw": sample()[0]},
            {"binding": bytes(100)},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(**change)

    @unittest.skipUnless(BASE.exists(), "requires archived sketch")
    def test_aba_and_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sketch = root / "sketch"
            source, _ = candidate.stage(BASE, sketch)
            self.assertEqual(source.encode(), reader.STAMP)
            ino = (sketch / "sketch.ino").read_text()
            pre = (
                PRE[: PRE.index("namespace m2window")]
                + '#include "m2_window_trace.h"\n#include "m2_link_observe.h"\n'
                + PRE[PRE.index("namespace m2consume") :]
            )
            pre = (
                pre[: pre.index("uint32_t readCapture")]
                + pre[pre.index("int commandMu;") :]
            )
            test = root / "test.cpp"
            test.write_text(
                pre
                + PRELUDE.replace(
                    "} capture,costTrace,voltageTrace,incident,linkProbe;",
                    "int refused=0;} capture,costTrace,voltageTrace,incident,linkProbe;",
                )
                + ino[
                    ino.index('#include "m2_retry_board.h"') : ino.index(
                        '#include "m2_page_trace.h"'
                    )
                ]
                + POST
            )
            exe = root / "test"
            subprocess.run(
                [
                    "clang++",
                    "-std=c++17",
                    "-I",
                    sketch,
                    "-I",
                    sketch / LIB,
                    test,
                    "-o",
                    exe,
                ],
                check=True,
            )
            request = HEADER.pack(b"M2P1", TAG, 109, reader.OFFSET, reader.WORDS)
            data = subprocess.check_output([exe], input=request)
            self.assertEqual(len(data), 192 * 4)
            for i in range(4):
                page = data[i * 192 : i * 192 + 192]
                self.assertEqual(page[:32], request)
                self.assertEqual(page[72:], bytes(120))
                words = struct.unpack_from("<10I", page, 32)
                self.assertEqual(words[5], int(bool(i)))
                if i:
                    with self.assertRaisesRegex(ValueError, "connection changed"):
                        reader.decode(words, marker(3), startup=BOOT, link_ids=(7, 9))
                else:
                    self.assertEqual(
                        reader.decode(words, marker(3), startup=BOOT, link_ids=(7, 9))[
                            "lock_samples"
                        ],
                        3,
                    )
