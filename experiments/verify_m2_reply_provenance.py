"""Compile the two staged state parsers on a fake UART. No device access."""

import argparse
import itertools
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from m2_reply_provenance import IDS, SIZE, decode

PREAMBLE = r"""
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <cstdio>
#include <vector>
#include <cassert>
#include "duck_config.h"
#include "protocol.h"
struct Uart {
  std::vector<uint8_t> data;
  unsigned i=0;
  int available(){return i<data.size();}
  uint8_t read(){return data[i++];}
} Serial1;
struct { uint32_t seq; } s;
"""
STUBS = r"""
int motorIndexById(uint8_t id){
  for(int i=0;i<15;i++) if(MOTOR_IDS[i]==id) return i;
  return -1;
}
void applyMotorFb(int id,int,int,int) {
  const int i=motorIndexById(id);
  if(i>=0) servoRxMask |= 1u<<i;
}
"""
MAIN = r"""
template<typename T> void emit(const T& t){fwrite(&t,1,sizeof(t),stdout);}
int main(){
  int reset;
  while((reset=getchar())!=EOF) {
    if(reset) {
      s.seq=0;
#ifdef ORIGIN
      firstIssue={};firstFullBit1={};firstNonfullBit1={};
      replyIssues=replyBit1Windows=replyNonfullBit1Windows=0;
#endif
    }
    int lo=getchar(),hi=getchar();
    assert(lo>=0 && hi>=0);
    Serial1.data.resize(lo+(hi<<8)); Serial1.i=0;
    assert(fread(Serial1.data.data(),1,Serial1.data.size(),stdin)==Serial1.data.size());
    resetServoParser();
    beginStateRead();
    ++s.seq;
    parseServoRx();
    collectingStateReplies=false;
    /* LATCH */
    emit(servoRxMask);emit(servoReplyDetail);emit(abnormalStateReply);
    emit(survey);emit(kneeLoadMask);emit(kneeLoad);emit(servoVoltage);
#ifdef ORIGIN
    ReplyPacket p;
    makeReplyPacket(p,1,s.seq); emit(p);
    makeReplyPacket(p,2,s.seq); emit(p);
    makeReplyPacket(p,3,s.seq); emit(p);
#endif
  }
}
"""


def compiled(folder, stream, instrumented):
    bus = (folder / "scs_bus.h").read_text()
    ino = (folder / "sketch.ino").read_text()
    if ("struct ReplyWindow {" in bus) != instrumented:
        raise ValueError("Provide the original sketch first and the DQO2 sketch second")
    # Exercise actual checksumming, state decisions and all evidence latches.
    start = (
        "    retainReplyWindow(s.seq);" if instrumented else "    survey.version = 2;"
    )
    latch = ino[ino.index(start) : ino.index("    surveySnapshot = survey;")]
    host_word = bus.index("static int16_t hostWord")
    src = (
        PREAMBLE
        + bus[
            bus.index("static uint16_t servoRxMask") : bus.index(
                "static int motorIndexById"
            )
        ]
        + STUBS
        + bus[host_word : bus.index("static uint16_t satPos", host_word)]
        + bus[
            bus.index("static void resetServoParser() {") : bus.index(
                "static void waitServoReply() {"
            )
        ]
        + MAIN.replace("/* LATCH */", latch)
    )
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "Arduino.h").write_text("#include <stdint.h>\n")
        (root / "replay.cpp").write_text(src)
        subprocess.run(
            [
                "c++",
                "-std=c++17",
                "-O2",
                *(["-DORIGIN"] if instrumented else []),
                "-I" + tmp,
                "-I" + str(folder),
                str(root / "replay.cpp"),
                "-o",
                str(root / "replay"),
            ],
            check=True,
        )
        return subprocess.check_output([root / "replay"], input=stream)


def packet(axis, code=0, status=0, length=12):
    data = {
        12: [0, 8, 0, 0, 28, 0, 78, 27, 0, status],
        2: [],
        4: [56, 7],
        9: [0, 8, 0, 0, 28, 0, 78],
    }[length]
    msg = bytes([axis, length, code, *data])
    return b"\xff\xff" + msg + bytes([(~sum(msg)) & 255])


def verify(base, overlay):
    stream = bytearray()
    cases = []
    axis = IDS[0]

    def add(payload, reset=True, target=axis):
        block = b"".join(payload if k == target else packet(k) for k in IDS)
        stream.extend(bytes([int(reset)]) + len(block).to_bytes(2, "little") + block)

    clean = packet(axis)
    corrupt = clean[:-1] + bytes([clean[-1] ^ 1])
    for data in [
        clean,
        b"",
        corrupt,
        packet(axis, 2, length=2) + clean,
        packet(axis, 2, length=4) + clean,
        packet(axis, 2, length=9) + clean,
        packet(axis, 0, 2) + clean,
        packet(axis, 2) + packet(axis, 0, 2),
    ]:
        add(data)
    # Distinct sticky windows including a later, unrelated error.
    add(b"")
    add(packet(axis, 0, 2) + clean, False)
    add(packet(axis, 3, 3), False)
    add(clean, False)
    # No full-length fault. An earlier absence or checksum failure must not
    # occupy the first non-full BIT1 slot. Verify the high bit of the 15-axis map.
    tip = IDS[-1]
    short = packet(tip, 2, length=2)
    echo = packet(tip, 2, length=4)
    tip_clean = packet(tip)
    for failed, first, second in [(b"", short, echo), (corrupt, echo, short)]:
        add(failed)
        add(first, False, tip)
        add(second + tip_clean, False, tip)
        add(tip_clean, False, tip)
    # An invalid short frame is not evidence of an actual code.
    add(short[:-1] + bytes([short[-1] ^ 1]), target=tip)
    # Multiple frames and classes in one window must count only once per class.
    add(short + echo + packet(tip, 2, 2), target=tip)
    for i, values in enumerate(itertools.product((0, 1, 2, 3, 8), repeat=4)):
        motor = IDS[i % len(IDS)]
        a, b, c, d = values
        add(packet(motor, a, b) + packet(motor, c, d), target=motor)
        cases.append((values, motor))
    n = 22 + len(cases)
    old = compiled(base, stream, False)
    new = compiled(overlay, stream, True)
    size, rem = divmod(len(old), n)
    assert size and not rem and len(new) == n * (size + 3 * SIZE)
    results = []
    for i in range(n):
        start = i * (size + 3 * SIZE)
        assert new[start : start + size] == old[i * size : (i + 1) * size], (
            f"Legacy evidence changed at {i}"
        )
        pos = start + size
        results.append(
            tuple(decode(new[pos + j * SIZE : pos + (j + 1) * SIZE]) for j in range(3))
        )

    assert all(item["axes"] is None for item in results[0])
    assert results[1][0]["axes"][axis]["header_or"] is None
    assert results[2][0]["axes"][axis]["bad_checksum_seen"]
    assert results[3][0]["axes"][axis]["short_header_or"] == 2
    assert results[4][0]["axes"][axis]["possible_read_echo"]
    assert results[5][0]["axes"][axis]["other_length_header_or"] == 2
    assert not results[5][0]["axes"][axis]["possible_read_echo"]
    assert all(pair[1]["axes"] is None for pair in results[:6])
    assert results[6][1]["axes"][axis]["first_abnormal_pair"] == [0, 2]
    assert results[7][1]["axes"][axis]["common_bits_same_packet"] == 0
    first, bit1, nonfull = results[11]
    assert nonfull["axes"] is None
    assert first["window_seq"] == 1 and first["axes"][axis]["header_or"] is None
    assert bit1["window_seq"] == 2 and bit1["axes"][axis]["first_abnormal_pair"] == [
        0,
        2,
    ]
    assert bit1["anomaly_windows"] == 3 and bit1["full_bit1_windows"] == 2
    for index in (15, 19):
        first, bit1, nonfull = results[index]
        assert first["window_seq"] == 1 and bit1["axes"] is None
        assert nonfull["window_seq"] == 2 and nonfull["nonfull_bit1_windows"] == 2
        assert nonfull["anomaly_windows"] == 3 and not nonfull["full_bit1_windows"]
        item = nonfull["axes"][tip]
        assert item["header_or"] is None and item["possible_read_echo"] == (index == 19)
        assert item["short_header_or"] == (2 if index == 15 else None)
        assert item["other_length_header_or"] == (2 if index == 19 else None)
    assert results[20][0]["axes"][tip]["bad_checksum_seen"]
    assert results[20][2]["axes"] is None
    for entry in results[21]:
        assert (
            entry["anomaly_windows"]
            == entry["full_bit1_windows"]
            == entry["nonfull_bit1_windows"]
            == 1
        )
        tip_row = entry["axes"][tip]
        assert tip_row["short_header_or"] == tip_row["other_length_header_or"] == 2
        assert tip_row["first_abnormal_pair"] == [2, 2]
    for ((a, b, c, d), motor), (first, bit1, nonfull) in zip(
        cases, results[22:], strict=True
    ):
        assert nonfull["axes"] is None
        row = first["axes"][motor]
        assert row["duplicate_full"] and row["duplicate"]
        assert row["first_abnormal_pair"] == (
            [a, b] if a or b else [c, d] if c or d else None
        )
        assert row["header_or"] == a | c and row["status_or"] == b | d
        assert row["common_bits_same_packet"] == ((a & b) | (c & d))
        assert row["fields_differed"] == (a != b or c != d)
        assert bool(bit1["axes"]) == bool((a | b | c | d) & 2)
    print(
        f"PASS {n} windows, {len(cases)} duplicate pairs, legacy state and latch unchanged"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("overlay", type=Path)
    args = cli.parse_args()
    verify(args.base, args.overlay)
