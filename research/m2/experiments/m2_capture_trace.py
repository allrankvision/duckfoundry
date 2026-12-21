"""Build a disposable M2B1 offline diagnostic from the pinned DISARM archive."""

import argparse
from pathlib import Path

if __package__:
    from . import m2_consume_trace as consume
else:
    import m2_consume_trace as consume

HEADER = Path(__file__).with_suffix(".h")


def stage(source, output):
    consume.stage(source, output)
    lib = output / consume.window.LIB
    (lib / HEADER.name).write_bytes(HEADER.read_bytes())
    transport = lib / "seriallink_transport.h"
    s = consume.replace(
        transport.read_text(),
        '#include "seriallink/link.h"',
        '#include "seriallink/link.h"\n#include "m2_capture_trace.h"',
    )
    transport.write_text(
        consume.replace(
            s,
            "        if (trace && (result || retrying))",
            """        if (trace) m2capture::rates().observe(link.baudRate(), result != 4);
        if (trace && (result || retrying))""",
        )
    )
    ino = output / "sketch.ino"
    s = consume.replace(
        ino.read_text(),
        "static void receiveCommand(",
        """
static_assert(m2capture::Offset == 2013 + m2consume::Header +
              (m2consume::W + m2consume::T) * m2consume::Capacity, "M2B1 offset");
static m2capture::Capture capture;
static uint32_t bindCapture(MsgPack::bin_t<uint8_t> bytes) {
  if (bytes.size() != 16 || !bridgeSessionReady()) return 0;
  if (k_mutex_lock(&commandMu, K_NO_WAIT) != 0) return 0;
  uint32_t result = 0;
  if (bridgeSessionReady()) {
    result = capture.bind(bytes.data(),bytes.size(),atomic_get(&registeredSession),
                          atomic_get(&bridgeReconnects),micros());
  }
  k_mutex_unlock(&commandMu);
  return result;
}
static uint32_t readCapture(uint32_t i) {
  if (i < m2capture::Offset) return readLocalResult(i);
  if (!atomic_get(&linkFrozen) || !atomic_get(&detailFrozen) || !bridgeSessionReady())
    return 0;
  return capture.read(i-m2capture::Offset,atomic_get(&registeredSession),
                      atomic_get(&bridgeReconnects),m2capture::rates());
}

static void receiveCommand(""",
    )
    s = consume.replace(
        s,
        "    auto *takeRow=consumeLog.reserveTake(seq+1u,got);",
        """    if (seq+1u == m2consume::Start-1) capture.close(seq+1u);
    auto *takeRow=consumeLog.reserveTake(seq+1u,got);""",
    )
    s = consume.replace(
        s,
        '  provideRoute("duck_m2_read", readLocalResult);',
        """  provideRoute("duck_m2_read", readCapture);
  provideRoute("duck_m2_tag", bindCapture);""",
    )
    ino.write_text(s)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
