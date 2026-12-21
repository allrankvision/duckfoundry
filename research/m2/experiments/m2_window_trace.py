"""Build a disposable, offline-only M2W1 diagnostic from the archived rt02 DISARM probe.

No device discovery, network, installation or changes to the source tree.
The frozen trace starts *after* all M2L1, M2D1 and M2Q1 words. It is never
queried during the measured interval. See m2_window_reader.py for decoding.
"""

import argparse
import hashlib
from pathlib import Path

SKETCH = "c2c9ce7e83c3308ba04bf4383119566ca9d4f0c5d24352877113aa92053b362d"
LIB = "libraries/Arduino_RouterBridge/src/"
HEADER = Path(__file__).with_suffix(".h")


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError("ambiguous or missing insertion: " + old[:60])
    return text.replace(old, new)


def read_source(source):
    if not source.is_dir() or source.is_symlink():
        raise ValueError("expected archived sketch directory")
    data = {}
    digest = hashlib.sha256()
    for file in sorted(source.rglob("*")):
        if file.is_symlink():
            raise ValueError("unexpected symlink")
        if file.is_dir():
            continue
        if not file.is_file():
            raise ValueError("unexpected input")
        name = file.relative_to(source).as_posix()
        data[name] = file.read_bytes()
        digest.update(name.encode() + b"\0" + hashlib.sha256(data[name]).digest())
    if digest.hexdigest() != SKETCH:
        raise ValueError("expected the exact rt02 DISARM sketch")
    return data


def stage(source, output):
    data = read_source(source)
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError("output must be outside the archive")
    sketch = data["sketch.ino"].decode()
    if "cmd.mode == DISARM &&" not in sketch or "setTorqueEnable(true)" in sketch:
        raise ValueError("not a DISARM probe")
    link_h = data[LIB + "seriallink/link.h"].decode()
    link_h = replace(
        link_h,
        '#include "frame.h"',
        '''#include "frame.h"
#include "../m2_window_trace.h"''',
    )
    link_h = replace(
        link_h,
        "    uint8_t txCount = 0;",
        """    m2window::Progress progress{};
    uint8_t txCount = 0;""",
    )
    link_h = replace(
        link_h,
        "    const Stats& stats()",
        """    // Only called by the transport while holding its existing mutex.
    void capture(m2window::Snapshot& out, uint32_t session, uint32_t us,
                 uint32_t bytes, bool ready) const {
        out.session = session;
        out.lockedUs = us;
        out.bytes = bytes;
        out.geometry = uint32_t(negMaxPayload) | (uint32_t(negWindow) << 16);
        out.queue = txCount | (uint32_t(txSent) << 8) | (uint32_t(peerWnd) << 16) |
                    (uint32_t(ready) << 24) | (1u << 25);
        out.progress = progress;
        out.retransmits = stat.retransmits;
        out.sentFrames = stat.txFrames;
    }
    const Stats& stats()""",
    )
    link = data[LIB + "seriallink/link.cpp"].decode()
    # Increment on decoded frames. Counting only net changes at the end of a UART
    # drain loses two consecutive credit changes that cancel each other out.
    link = replace(
        link,
        "    nonce = sessionNonce;",
        """    progress = {};
    nonce = sessionNonce;""",
    )
    link = replace(
        link,
        "            txCount -= n;",
        """            progress.acknowledged += n;
            progress.ackMs = now;
            txCount -= n;""",
    )
    link = replace(
        link,
        "        peerWnd = f.wnd;",
        """        if (peerWnd != f.wnd) {
            ++progress.credits;
            progress.creditMs = now;
        }
        peerWnd = f.wnd;""",
    )
    link = replace(
        link,
        "uint32_t Link::poll(uint32_t now) {",
        """uint32_t Link::poll(uint32_t now) {
    ++progress.polls;
    progress.pollMs = now;""",
    )
    transport = data[LIB + "seriallink_transport.h"].decode()
    bridge = data[LIB + "bridge.h"].decode()
    old = "uint32_t* packet = nullptr) {"
    new = "uint32_t* packet = nullptr, m2window::Snapshot* trace = nullptr, bool retrying = false) {"
    transport = replace(transport, old, new)
    transport = replace(
        transport,
        "        else if (link.write(data, len) != len) result = 5;",
        """        // Capture the pre-write state of retries and rejections. First attempts
        // that meet the capacity test avoid a clock read in the common case.
        if (trace && (result || retrying))
            link.capture(*trace, session(), micros(), uint32_t(packet ? packet[0] : link.writable()) |
                         (uint32_t(len) << 16), ready());
        if (!result && link.write(data, len) != len) {
            result = 5;
            // The write may have consumed bytes. No pre-write queue snapshot
            // can be claimed for this unexpected first-attempt short write.
        }""",
    )
    bridge = replace(bridge, old, new)
    bridge = replace(
        bridge,
        "packer.size(), session, reason, packet);",
        "packer.size(), session, reason, packet, trace, retrying);",
    )
    session = data["measured_seat_session.h"].decode()
    session = replace(
        session,
        "static uint32_t readLocalResult(uint32_t i) {",
        """static m2window::Log windowLog;
static_assert(m2link::Count + m2drops::Count + m2rt::Words == 277, "M2W1 offset");
static uint32_t readLocalResult(uint32_t i) {""",
    )
    session = replace(
        session,
        "return j<m2rt::Words ? m2rt::m[j] : 0;",
        "return j<m2rt::Words ? m2rt::m[j] : windowLog.read(j-m2rt::Words);",
    )
    sketch = replace(
        sketch,
        "        ok=Bridge.tryNotify(method,payload,&reason,&reportSession,packet);",
        """        m2window::Snapshot window{};
        const uint32_t attemptUs=micros();
        ok=Bridge.tryNotify(method,payload,&reason,&reportSession,packet,
                            m2rt::recording ? &window : nullptr,attempts>1);
        if(m2rt::recording)
          windowLog.record(bootReportSeq,channel,attempts,reason,reportSession,
                           attemptUs,micros(),window);""",
    )
    data.update(
        {
            "sketch.ino": sketch.encode(),
            "measured_seat_session.h": session.encode(),
            LIB + "bridge.h": bridge.encode(),
            LIB + "seriallink_transport.h": transport.encode(),
            LIB + "seriallink/link.h": link_h.encode(),
            LIB + "seriallink/link.cpp": link.encode(),
            LIB + HEADER.name: HEADER.read_bytes(),
        }
    )
    output.mkdir(parents=True, exist_ok=False)
    for name, blob in data.items():
        dest = output / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(blob)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
