"""Add diagnostic-only DQO2 evidence to a disposable build tree.

Preserve the original parser decisions, telemetry and stop paths. Record the
first anomaly, first full-length BIT1, and first non-full-length BIT1 separately.
The last category includes possible request echoes. These counts overlap.
A matching ID and checksum still cannot establish request ownership.
"""

import struct
from pathlib import Path

from m2_boot_survey import IDS

HEADER = struct.Struct("<4sB3s5I")
MASKS = struct.Struct("<9H")
SIZE = HEADER.size + MASKS.size + 7 * len(IDS) + 1

CAPTURE = """
// DQO2: independent state-read evidence. Only the existing parser consumes bytes.
struct ReplyWindow {
  uint16_t full, shortReply, other, duplicate, duplicateFull;
  uint16_t differing, possibleReadEcho, badChecksum, invalidPosition;
  uint8_t firstHeader[15], firstStatus[15], headerOr[15], statusOr[15];
  uint8_t commonBits[15], shortOr[15], otherOr[15], reserved;
};
static_assert(NUM_MOTORS == 15 && sizeof(ReplyWindow)==124, "DQO2 window");
static ReplyWindow replyWindow = {};
static void recordStateReply(unsigned i, uint8_t length, uint8_t code, uint8_t status) {
  ReplyWindow &w = replyWindow;
  const uint16_t bit = uint16_t(1u << i);
  if ((w.full | w.shortReply | w.other) & bit) w.duplicate |= bit;
  if (length == 12) {
    if (w.full & bit) w.duplicateFull |= bit;
    w.full |= bit;
    if (code != status) w.differing |= bit;
    if ((code || status) && !(w.headerOr[i] || w.statusOr[i])) {
      w.firstHeader[i] = code;
      w.firstStatus[i] = status;
    }
    w.headerOr[i] |= code;
    w.statusOr[i] |= status;
    w.commonBits[i] |= uint8_t(code & status);
  } else if (length == 2) {
    w.shortReply |= bit;
    w.shortOr[i] |= code;
  } else {
    w.other |= bit;
    w.otherOr[i] |= code;
    if (length == 4 && code == 2) w.possibleReadEcho |= bit;
  }
}
"""

HOOK = """          if (stateReply) recordStateReply(unsigned(idx),dataLen,servoRxBuffer[4],
                                               dataLen==12 ? servoRxBuffer[14] : 0);
"""

LATCH = """
// Snapshots and counts are accessed under stateMu. Counts saturate per boot.
struct ReplyRecord {
  uint32_t seq;
  ReplyWindow evidence;
};
struct ReplyPacket {
  uint8_t magic[4], slot, reserved[3];
  uint32_t reportSeq, windowSeq, anomalies, bit1Windows, nonfullBit1Windows;
  ReplyWindow evidence;
};
static_assert(sizeof(ReplyPacket)==152, "DQO2 packet");
static ReplyRecord firstIssue = {}, firstFullBit1 = {}, firstNonfullBit1 = {};
static uint32_t replyIssues = 0, replyBit1Windows = 0, replyNonfullBit1Windows = 0;
static void retainReplyWindow(uint32_t seq) {
  ReplyWindow &w = replyWindow;
  w.badChecksum = servoReplyDetail.badChecksumMask;
  w.invalidPosition = servoReplyDetail.invalidPositionMask;
  uint8_t codes = 0, nonfull = 0;
  for (unsigned i=0;i<15;++i) {
    codes |= w.headerOr[i] | w.statusOr[i];
    nonfull |= w.shortOr[i] | w.otherOr[i];
  }
  if (codes || w.full!=0x7fff || w.duplicate || w.shortReply || w.other ||
      w.badChecksum || w.invalidPosition) {
    if (!replyIssues) firstIssue = {seq,w};
    if (replyIssues!=0xffffffffu) ++replyIssues;
  }
  if (codes & 2) {
    if (!replyBit1Windows) firstFullBit1 = {seq,w};
    if (replyBit1Windows!=0xffffffffu) ++replyBit1Windows;
  }
  if (nonfull & 2) {
    if (!replyNonfullBit1Windows) firstNonfullBit1 = {seq,w};
    if (replyNonfullBit1Windows!=0xffffffffu) ++replyNonfullBit1Windows;
  }
}
static void makeReplyPacket(ReplyPacket &out, unsigned slot, uint32_t reportSeq) {
  const ReplyRecord &r = slot==1 ? firstIssue : (slot==2 ? firstFullBit1 : firstNonfullBit1);
  out = {{'D','Q','O','2'},uint8_t(slot),{},reportSeq,r.seq,replyIssues,
         replyBit1Windows,replyNonfullBit1Windows,r.evidence};
}
"""

COPY = """    // Copy flags and payload while the current snapshot is locked.
    static ReplyPacket origin;
    const unsigned originSlot = reports%500==17 ? 1 :
      (reports%500==29 ? 2 : (reports%500==87 ? 3 : 0));
    const bool originPending = originSlot && !(snapshot.flags & (2u|8u|16u)) &&
      (!trace.session || trace.off==1) && !rawEveryTick && !reportEdge;
    if (originPending) makeReplyPacket(origin,originSlot,snapshot.seq);
"""

REPORT = """    if (originPending && !k_sem_count_get(&reportReady)) {
      MsgPack::bin_t<uint8_t> record;
      record.resize(sizeof(origin));
      memcpy(record.data(),&origin,sizeof(origin));
      if (!Bridge.tryNotify("duck_reply_origin",record,nullptr,&reportSession))
        atomic_inc(&notifyDrops);
    }
"""

HOST = """
# DQO2 contains historical bytes only. Decode and validate observations offline.
_reply_origins = [None]*3
def _reply_origin_fresh(now):
    stamp=getattr(controller,'rx_time',None)
    return (controller.feedback is not None and type(stamp) in (int,float)
            and stamp>0 and 0<=now-stamp<.075)

def receive_reply_origin(raw):
    from struct import unpack_from
    from time import monotonic
    if (not isinstance(raw,(bytes,bytearray,list)) or len(raw)!=152 or
        (isinstance(raw,list) and any(type(v) is not int or not 0<=v<=255 for v in raw))):
        _reply_origins[:]=[None]*3
        return
    buf=bytes(raw)
    slot=buf[4]
    if buf[:4]!=b'DQO2' or slot not in (1,2,3) or any(buf[5:8]) or buf[-1]:
        _reply_origins[:]=[None]*3
        return
    _reply_origins[slot-1]=None
    key=(controller.trace_session,controller.trace_epoch)
    fb=controller.feedback
    now=monotonic()
    report,window,issues,full,nonfull=unpack_from('<5I',buf,8)
    count=(issues,full,nonfull)[slot-1]
    age=(report-window)&0xffffffff
    if (fb is None or report!=fb.seq or not _reply_origin_fresh(now)
            or max(full,nonfull)>issues
            or any(mask&0x8000 for mask in unpack_from('<9H',buf,28))
            or (not count and (window or any(buf[28:])))
            or (count and (age>=0x80000000 or (count!=0xffffffff and count>age+1)))):
        return
    if count:
        for number,total,values in ((2,full,buf[76:106]),(3,nonfull,buf[121:151])):
            present=any(v&2 for v in values)
            if ((not total and present) or
                ((slot==number or total==issues<0xffffffff) and not present)):
                return
    _reply_origins[slot-1]=(key,now,buf.hex())

def reply_origin_status():
    from time import monotonic
    key=(controller.trace_session,controller.trace_epoch)
    now=monotonic()
    fresh=_reply_origin_fresh(now)
    packets=[v[2] if fresh and v and v[0]==key and 0<=now-v[1]<=8 else None
             for v in tuple(_reply_origins)]
    return dict(first_anomaly=packets[0],first_full_bit1=packets[1],first_nonfull_bit1=packets[2],
                simultaneous=False,historical_only=True,hardware_clearance=False)
"""


def decode(packet):
    """Decode one slot. Absent replies are unknown. Counts refer to report time."""
    if not isinstance(packet, (bytes, bytearray)) or len(packet) != SIZE:
        raise ValueError("Bad DQO2 size")
    magic, slot, reserved, report, seq, issues, bit1, nonfull = HEADER.unpack_from(
        packet
    )
    if (
        magic != b"DQO2"
        or slot not in (1, 2, 3)
        or any(reserved)
        or packet[-1]
        or max(bit1, nonfull) > issues
    ):
        raise ValueError("Bad DQO2 envelope")
    result = {
        "slot": ("first_anomaly", "first_full_bit1", "first_nonfull_bit1")[slot - 1],
        "report_seq": report,
        "window_seq": None,
        "anomaly_windows": issues,
        "full_bit1_windows": bit1,
        "nonfull_bit1_windows": nonfull,
        "axes": None,
        "hardware_clearance": False,
        "root_cause": None,
    }
    count = (issues, bit1, nonfull)[slot - 1]
    if not count:
        if seq or any(packet[HEADER.size :]):
            raise ValueError("Nonempty uncaptured slot")
        return result
    age = (report - seq) & 0xFFFFFFFF
    if age >= 0x80000000 or (count != 0xFFFFFFFF and count > age + 1):
        raise ValueError("Unordered or inconsistent capture sequence")
    masks = MASKS.unpack_from(packet, HEADER.size)
    if any(m & 0x8000 for m in masks):
        raise ValueError("Invalid axis mask")
    axes = {}
    anomaly = bool(masks[0] != 32767 or any(masks[1:]))
    any_bit1 = any_nonfull = False
    for i, motor in enumerate(IDS):
        full, short, other, dup, repeat, differ, echo, bad, invalid = (
            bool(m & (1 << i)) for m in masks
        )
        h, s, h_all, s_all, common, ack, extra = packet[
            HEADER.size + MASKS.size + i : -1 : len(IDS)
        ]
        if (
            (not full and (h_all or s_all or invalid or repeat or differ))
            or (not short and ack)
            or (not other and extra)
            or (echo and not extra & 2)
            or (repeat and not dup)
            or (dup and not (full or short or other))
            or (sum((full, short, other)) > 1 and not dup)
            or (dup and full and not (short or other or repeat))
            or h & ~h_all
            or s & ~s_all
            or common & ~(h_all & s_all)
            or (h & s) & ~common
            or bool(h | s) != bool(h_all | s_all)
            or (not differ and (h != s or h_all != s_all or common != h_all))
            or (differ and not (h_all or s_all))
            or (not repeat and (h != h_all or s != s_all or differ != (h != s)))
        ):
            raise ValueError("Contradictory DQO2 evidence")
        anomaly |= bool(h_all | s_all)
        any_bit1 |= bool((h_all | s_all) & 2)
        any_nonfull |= bool((ack | extra) & 2)
        axes[motor] = {
            "full_seen": full,
            "duplicate": dup,
            "duplicate_full": repeat,
            "bad_checksum_seen": bad,
            "invalid_position_seen": invalid,
            "possible_read_echo": echo,
            "first_abnormal_pair": [h, s] if h or s else None,
            "header_or": h_all if full else None,
            "status_or": s_all if full else None,
            "common_bits_same_packet": common if full else None,
            "fields_differed": differ if full else None,
            "short_header_or": ack if short else None,
            "other_length_header_or": extra if other else None,
        }
    # When all anomalous windows belong to a category, every retained
    # anomalous window must contain that category. Saturation destroys equality.
    if (
        not anomaly
        or ((slot == 2 or bit1 == issues < 0xFFFFFFFF) and not any_bit1)
        or (any_bit1 and not bit1)
        or ((slot == 3 or nonfull == issues < 0xFFFFFFFF) and not any_nonfull)
        or (any_nonfull and not nonfull)
    ):
        raise ValueError("Invalid capture reason")
    result.update(axes=axes, window_seq=seq)
    return result


def transform(bus, sketch, host):
    """Overlay a fresh source tree or a tree already instrumented with DQE1."""
    if any("DQR1" in text or "DQO2" in text for text in (bus, sketch, host)):
        raise ValueError("Already staged")

    def before(text, anchor, prefix):
        if text.count(anchor) != 1:
            raise ValueError("Missing or ambiguous overlay anchor")
        return text.replace(anchor, prefix + anchor)

    # Keep custom C++ types and functions together. Arduino auto-generates
    # prototypes above local type declarations in the primary sketch.
    bus = before(bus, "static void beginStateRead() {", CAPTURE + LATCH)
    bus = before(bus, "  pairValid = 0;", "  replyWindow = {};\n")
    bus = before(bus, "          if (stateReply && dataLen == 12) {", HOOK)
    sketch = before(
        sketch, "    survey.version = 2;", "    retainReplyWindow(s.seq);\n"
    )
    sketch = before(
        sketch,
        "    k_mutex_unlock(&stateMu);\n    const uint32_t step = paired.seq",
        COPY,
    )
    sketch = before(
        sketch, "    if (!poweredSnapshot && reports % 100 == 53) {", REPORT
    )
    host = before(host, "_boot_snapshot = None", HOST)
    host = before(
        host,
        "    'duck_boot_survey': receive_boot_survey,",
        "    'duck_reply_origin': receive_reply_origin,\n",
    )
    host = before(
        host,
        "ui.expose_api('GET', '/api/servo/boot-survey', boot_survey)",
        "ui.expose_api('GET', '/api/servo/reply-origin', reply_origin_status)\n",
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
    for p, text in zip(paths, outputs, strict=True):
        p.write_text(text)
