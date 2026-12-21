import sys
from unittest.mock import patch
import test_m2_terminal_replay as replay
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import m2_terminal_boot
import m2_terminal_reader as reader
from test_m2_terminal_trace import ARGS, BASE, PRE, TAG

MOCK = r"""
#include <array>
int binds=0;
uint32_t bindOnce(const MsgPack::bin_t<uint8_t>& b){
 ++binds;return b.size()==16?m2capture::Magic:0;
}
"""
MAIN = r"""
#include "m2_page_trace.h"
int main(int argc,char** argv){
 MsgPack::bin_t<uint8_t> tag(16,0x58);
 std::array<uint8_t,100> zero{};
 assert(bindCapture(tag)==zero && !binds);
 uint8_t pair[32]{};
 m2boot::publish(0,pair);
 assert(bindCapture(tag)==zero && !binds);
 for(unsigned i=0;i<32;i++)pair[i]=(i%16)+argv[1][0];
 m2boot::publish(0,pair);
 assert(bindCapture(tag)==zero && !binds);
 pair[31]++;
 m2boot::publish(-1,pair);
 assert(bindCapture(tag)==zero && !binds);
 m2boot::publish(0,pair);
 auto binding=bindCapture(tag);
 assert(binds==1 && binding!=zero);
 pair[0]++;
 m2boot::publish(0,pair);
 terminalTrace.receive(0,0,8,2,100);
 assert(terminalTrace.select(0,0,100,5005,120,1));
 terminalTrace.adopted(136);
 std::vector<uint8_t> request(32);
 assert(fread(request.data(),1,32,stdin)==32);
 auto reply=m2page::read(request);
 assert(fwrite(binding.data(),1,100,stdout)==100);
 assert(fwrite(reply.data(),1,192,stdout)==192);
}
"""


class Startup(unittest.TestCase):
    @unittest.skipUnless(BASE.exists(), "requires pinned rt02")
    def test_separate_processes(self):
        with tempfile.TemporaryDirectory() as root:
            sketch = Path(root) / "sketch"
            stamp, _ = m2_terminal_boot.stage(BASE, sketch)
            self.assertEqual(stamp.encode(), reader.BOOT_STAMP)
            ino = (sketch / "sketch.ino").read_text()
            cpp = Path(root) / "test.cpp"
            cpp.write_text(
                PRE
                + MOCK
                + ino[
                    ino.index('#include "m2_terminal_boot.h"') : ino.index(
                        "static uint32_t readCapture("
                    )
                ]
                + ino[
                    ino.index('#include "m2_terminal_trace.h"') : ino.index(
                        '#include "m2_page_trace.h"'
                    )
                ]
                + MAIN
            )
            exe = Path(root) / "test"
            subprocess.run(
                [
                    os.getenv("CXX", "c++"),
                    "-std=c++17",
                    "-I",
                    str(sketch),
                    str(cpp),
                    "-o",
                    str(exe),
                ],
                check=True,
            )

            def run(seed):
                raw = subprocess.check_output(
                    [str(exe), seed],
                    input=reader.HEADER.pack(b"M2P1", TAG, 105, 4186, 16),
                )
                return raw[:100], raw[100:]

            a, one = run("A")
            b, two = run("B")
            args = ARGS | dict(binding=a, startup=a[84:])
            report = reader.review(one, **args)
            self.assertTrue(report["startup_sample_matched"] and report["adopted"])
            self.assertFalse(
                report["request_identity_verified"]
                or report["physical_release_verified"]
            )
            self.assertEqual(one[:80], two[:80])
            with patch.dict(sys.modules, {"msgpack": replay.msgpack}):

                def exchange(page):
                    packet = replay.msgpack.packb(
                        [1, 106, None, page], use_bin_type=True
                    )
                    return replay.Replay().exchange(packet, expected=args, words=16)

                self.assertEqual(exchange(one), report)
                with self.assertRaises(ValueError):
                    exchange(two)
            for page, opts in [
                (two, args),
                (one, args | dict(binding=b)),
                (one, ARGS),
                (one, args | dict(startup=b[84:])),
                (one, args | dict(binding=a[:84] + bytes(16), startup=bytes(16))),
            ]:
                with self.assertRaises(ValueError):
                    reader.review(page, **opts)
            # Identical startup entropy after a simulated reset is indistinguishable.
            self.assertEqual(run("A"), (a, one))
