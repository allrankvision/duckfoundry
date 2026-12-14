"""Offline overlay for lossless boot-read diagnostics. No new servo transactions.

DQE1 preserves checksummed header evidence independently of DQB1's accepted
values. An address labels the read window, not the origin of a late reply.
The observation never establishes motor health or permits motion.
"""

import struct
from pathlib import Path

from m2_boot_survey import IDS

REGS = (40, 0, 1, 3, 4, 13, 14, 15, 18, 19, 20, 62, 63, 65)
SIZE = 218
ROW = struct.Struct("<4H6B")
CAPTURE = """
// Immutable except while captureBootSurvey runs, before surveyReady is set.
// Four uint16 masks followed by six bytes per axis. Explicit little endian.
static uint8_t bootEvidence[218] = {'D','Q','E','1'};
static uint8_t *observingBoot = nullptr;
static uint8_t bootColumn = 0;
static void bootTag(unsigned offset) {
  observingBoot[offset + bootColumn/8] |= uint8_t(1u << (bootColumn%8));
}
static bool bootHas(unsigned offset) {
  return observingBoot[offset + bootColumn/8] & uint8_t(1u << (bootColumn%8));
}
static void observeBootReply(uint8_t length, uint8_t code, uint8_t value) {
  // A read request echoed by the half-duplex UART has length 4. Its opcode
  // (0x02) is not a fault. Never associate ACK-only replies with a value.
  if (length == 2) {
    bootTag(6);
    observingBoot[9] |= code;
  } else if (length == 3) {
    if (bootHas(2)) {
      observingBoot[12] |= 1;
      if (!code && bootHas(4)) observingBoot[12] |= 2;
      if (code && !bootHas(4)) observingBoot[12] |= 4;
    }
    bootTag(2);
    if (code) {
      if (!observingBoot[10]) {
        observingBoot[10] = bootColumn + 1;
        observingBoot[11] = code;
      }
      bootTag(4);
      observingBoot[8] |= code;
    }
    if (bootColumn==13) observingBoot[13] |= value;
  }
}
"""
HOOK = """          if (observingBoot && sid == servoByteReadId && servoByteReadId <= 253)
            observeBootReply(dataLen,servoRxBuffer[4],dataLen==3 ? servoRxBuffer[5] : 0);
"""
LOCKED = """    const uint32_t bootReportSeq = snapshot.seq;
    const bool bootReportEligible = !(snapshot.flags & (2u|8u|16u));
"""
REPORT = """
    // The primary state packet was accepted. No queue, retry or bus I/O here.
    if (atomic_get(&surveyReady) && bootReportEligible &&
        (!trace.session || trace.off==1) && !rawEveryTick && !reportEdge &&
        reports % 500 == 73 && !k_sem_count_get(&reportReady)) {
      MsgPack::bin_t<uint8_t> log;
      log.resize(sizeof(bootEvidence));
      memcpy(log.data(),bootEvidence,sizeof(bootEvidence));
      for(unsigned j=0;j<4;++j) log.data()[4+j]=uint8_t(bootReportSeq >> (8*j));
      if (!Bridge.tryNotify("duck_boot_error",log,nullptr,&reportSession))
        atomic_inc(&notifyDrops);
    }
"""
HOST = """
# Separate from the DQB1 value cache. This is historical evidence only.
_boot_error_cache = None
def _boot_key():
    return controller.trace_session,controller.trace_epoch

def receive_boot_error(raw):
    global _boot_error_cache
    from time import monotonic
    _boot_error_cache=None
    if not isinstance(raw,(bytes,bytearray,list)) or len(raw)!=218:
        return
    if isinstance(raw,list) and any(type(x) is not int or not 0<=x<=255 for x in raw):
        return
    value=bytes(raw)
    key=_boot_key()
    fb=controller.feedback
    receipt=getattr(controller,'rx_time',None)
    now=monotonic()
    seq=int.from_bytes(value[4:8],'little')
    if (value[:4]!=b'DQE1' or fb is None or fb.seq!=seq
        or type(receipt) not in (int,float) or not 0<=now-receipt<.075):
        return
    for i in range(8,218,14):
        row=value[i:i+14]
        a,b,c,d=(int.from_bytes(row[j:j+2],'little') for j in (0,2,4,6))
        ec,sc,first,code,flags,status=row[8:]
        if (a not in (1,0x3fff) or (b|d)&~a or c&~b or flags&~7
           or bool(c)!=bool(ec) or bool(c)!=bool(first) or bool(c)!=bool(code)
           or (sc and not d) or code&~ec or (status and not b&8192)
           or (a!=1 and not b&1) or first!=(c&-c).bit_length()
           or (flags&6 and (not flags&1 or not c)) or (flags&1 and not b)):
            return
    if key==_boot_key() and controller.feedback is fb and controller.rx_time==receipt:
        _boot_error_cache=(key,now,value.hex())

def boot_error_status():
    from time import monotonic
    entry=_boot_error_cache
    if entry is None or entry[0]!=_boot_key() or not 0<=monotonic()-entry[1]<=8:
        return dict(boot_only=True,packet=None)
    return dict(boot_only=True,packet=entry[2])
"""


def decode(packet):
    """Decode an immutable capture, never turn a missing value into a healthy zero."""
    if (
        not isinstance(packet, (bytes, bytearray))
        or len(packet) != SIZE
        or packet[:4] != b"DQE1"
    ):
        raise ValueError("Invalid header snapshot")
    axes = {}
    for index, motor in enumerate(IDS):
        a, b, c, d, ec, sc, first, code, flags, status = ROW.unpack_from(
            packet, 8 + index * ROW.size
        )
        if (
            a not in (1, 0x3FFF)
            or (b | d) & ~a
            or c & ~b
            or flags & ~7
            or bool(c) != bool(ec)
            or bool(c) != bool(first)
            or bool(c) != bool(code)
            or (sc and not d)
            or code & ~ec
            or (status and not b & 8192)
            or (a != 1 and not b & 1)
            or first != (c & -c).bit_length()
            or (flags & 6 and (not flags & 1 or not c))
            or (flags & 1 and not b)
        ):
            raise ValueError("Contradictory header evidence")

        def windows(mask):
            return [addr for i, addr in enumerate(REGS) if mask & (1 << i)]

        axes[motor] = {
            "attempted": windows(a),
            "returned": windows(b),
            "error_windows": windows(c),
            "short_windows": windows(d),
            "error_or": ec if b else None,
            "short_error_or": sc if d else None,
            "first_error_window": REGS[first - 1] if first else None,
            "first_error": code or None,
            "duplicate": bool(flags & 1),
            "clean_after_error": bool(flags & 2),
            "error_after_clean": bool(flags & 4),
            "status_data_or": status if b & 8192 else None,
        }
    return {
        "report_seq": int.from_bytes(packet[4:8], "little"),
        "axes": axes,
        "boot_only": True,
        "hardware_clearance": False,
    }


def transform(bus, sketch, host):
    """Fail closed on any changed marker. Construct all three outputs before writing."""

    def insert(source, anchor, prefix):
        if source.count(anchor) != 1 or prefix in source:
            raise ValueError("Unexpected or already modified source")
        return source.replace(anchor, prefix + anchor)

    if (
        ",".join(map(str, REGS)) not in sketch
        or "const ProbeLog trace = probeSnapshot;" not in sketch
    ):
        raise ValueError("Unknown inventory or trace format")
    bus = insert(bus, "static void parseServoRx() {", CAPTURE)
    bus = insert(bus, "          if (stateReply && dataLen == 12) {", HOOK)
    sketch = insert(
        sketch,
        "      const bool seen = readServoByte(MOTOR_IDS[i], regs[j], value, 2);",
        "      observingBoot=bootEvidence + 8 + 14*i; bootColumn=j; bootTag(0);\n",
    )
    sketch = insert(
        sketch,
        "      if (j == 0 && (!seen || value != 0)) break;",
        "      observingBoot=nullptr;\n",
    )
    sketch = insert(
        sketch,
        "    rawEveryTick = rawSnapshotEveryTick;\n    k_mutex_unlock(&stateMu);",
        LOCKED,
    )
    sketch = insert(
        sketch, "    if (!poweredSnapshot && reports % 100 == 53) {", REPORT
    )
    host = insert(host, "_boot_snapshot = None", HOST)
    host = insert(
        host,
        "    'duck_boot_survey': receive_boot_survey,",
        "    'duck_boot_error': receive_boot_error,\n",
    )
    host = insert(
        host,
        "ui.expose_api('GET', '/api/servo/boot-survey', boot_survey)",
        "ui.expose_api('GET', '/api/servo/boot-error', boot_error_status)\n",
    )
    compile(host, "main.py", "exec")
    return bus, sketch, host


def stage(root: Path):
    paths = (
        root / "sketch/scs_bus.h",
        root / "sketch/sketch.ino",
        root / "host/main.py",
    )
    outputs = transform(*(p.read_text() for p in paths))
    for path, text in zip(paths, outputs, strict=True):
        path.write_text(text)
