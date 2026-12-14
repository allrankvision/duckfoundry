"""Offline DQJ1 overlay for a DQE1 + DQO2 tree. Boot evidence only.

Each window is a separate single-byte read. Never infer an atomic word,
effective current, unique physical identity, or permission to move.
"""

from inspect import getsource
from pathlib import Path

from m2_boot_survey import IDS

REGS = (40, 16, 17, 28, 29, 33, 38, 21, 22, 44, 45, 46, 47, 48, 49, 50, 51, 69, 70, 40)
SIZE = 216

BUS = """
// DQJ1. Only non-null during additional boot windows, never during control.
static uint8_t *settingsWindow = nullptr;
static uint8_t settingsRegister;
static void observeSettings(uint8_t sid, uint8_t len) {
  uint8_t *w=settingsWindow;
  if (sid!=servoByteReadId || sid>253) { w[0]|=64; return; }
  const uint8_t code=servoRxBuffer[4];
  // A possible echo is not a status byte. Other lengths invalidate the value.
  if (len==4 && code==2 && servoRxBuffer[5]==settingsRegister && servoRxBuffer[6]==1) {
    w[0]|=128; return;
  }
  if (len!=2 && len!=3) { w[0]|=64; return; }
  const unsigned k=w[1];
  if (k<4) {
    if (len==2) w[0]|=1u<<k;
    w[2+k]=code;
    if (len==3) w[6+k]=servoRxBuffer[5];
  } else {
    // On overflow retain three exact replies plus a union, never a valid byte.
    w[5]|=code;
    if (len==2) w[0]|=8;
    w[9]=0;
  }
  if (k<255) ++w[1];
}
"""

CAPTURE = """
// Published once after all writes. No changes to the earlier DQB1/DQE1 rows.
static uint8_t settingsRows[15][200] = {};
static uint32_t settingsHash=2166136261u, settingsDuration=0;
static atomic_t settingsReady = ATOMIC_INIT(0);
static bool settingsRead(unsigned i, unsigned j, uint8_t addr) {
  uint8_t *w=settingsRows[i]+10*j;
  w[0]=16;
  settingsRegister=addr;
  settingsWindow=w;
  uint8_t unused=0;
  // One standard read. Wait the full response window to collect duplicates.
  readServoByte(MOTOR_IDS[i],addr,unused,1);
  settingsWindow=nullptr;
  return (w[0]&127)==16 && w[1]==1 && !w[2] && !w[6];
}
static void captureBootSettings() {
  static_assert(NUM_MOTORS==15, "DQJ1 axis count");
  constexpr uint8_t regs[]={16,17,28,29,33,38,21,22,44,45,46,47,48,49,50,51,69,70};
  static_assert(sizeof(regs)==18, "DQJ1 settings");
  bool off=true;
  for (unsigned i=0;i<15;++i) {
    const uint8_t *v=surveyBytes+4+16*i, *e=bootEvidence+8+14*i;
    if (!(v[0]&1) || v[2] || !(e[2]&1) || ((e[4]|e[6])&1) || (e[12]&1)) off=false;
  }
  for (unsigned i=0;off && i<15;++i) {
    const bool before=settingsRead(i,0,40);
    if (before)
      for (unsigned j=0;j<18;++j) settingsRead(i,j+1,regs[j]);
    const bool after=settingsRead(i,19,40);
    off=before && after;
  }
  for (const auto &row:settingsRows)
    for (uint8_t v:row) settingsHash=(settingsHash^v)*16777619u;
}
"""

STARTUP = """  const uint32_t settingsStart=micros();
  captureBootSettings();
  settingsDuration=micros()-settingsStart;
  if (settingsDuration>0xffffffu) settingsDuration=0xffffffu;
  atomic_set(&settingsReady,1);
"""

REPORT = """
    // DQJ1 rows are immutable. Eligibility and report sequence were read under stateMu.
    const unsigned settingsTick=reports%500;
    if (settingsTick>=104 && settingsTick<=384 && settingsTick%20==4 &&
        atomic_get(&settingsReady) && bootReportEligible && (!trace.session || trace.off==1) &&
        !rawEveryTick && !reportEdge && !k_sem_count_get(&reportReady)) {
      const unsigned axis=(settingsTick-104)/20;
      MsgPack::bin_t<uint8_t> part;
      part.resize(216);
      uint8_t *p=part.data();
      memcpy(p,"DQJ1",4);
      for (unsigned j=0;j<4;++j) {
        p[4+j]=uint8_t(bootReportSeq>>(8*j));
        p[8+j]=uint8_t(settingsHash>>(8*j));
      }
      for (unsigned j=0;j<3;++j) p[12+j]=uint8_t(settingsDuration>>(8*j));
      p[15]=uint8_t(axis);
      memcpy(p+16,settingsRows[axis],200);
      if (!Bridge.tryNotify("duck_boot_settings",part,nullptr,&reportSession))
        atomic_inc(&notifyDrops);
    }
"""


def _settings_parse(p):
    if len(p) != 216 or p[:4] != b"DQJ1" or p[15] >= 15:
        raise ValueError("bad settings fragment")
    entries = []
    for off in range(16, 216, 10):
        row = p[off : off + 10]
        flags, count = row[:2]
        used = min(count, 4)
        short = flags & 15
        attempted = bool(flags & 16)
        if (
            not attempted
            and any(row)
            or short >> used
            or any(row[2 + used : 6])
            or any(row[6 + used :])
            or any(short >> i & 1 and row[6 + i] for i in range(used))
            or count > 4
            and row[9]
        ):
            raise ValueError("inconsistent read window")
        exact = used if count <= 4 else 3
        replies = [
            {
                "short": bool(short >> i & 1),
                "header": row[2 + i],
                "raw": None if short >> i & 1 else row[6 + i],
            }
            for i in range(exact)
        ]
        entries.append(
            {
                "attempted": attempted,
                "replies": replies,
                "count": count,
                "saturated": count == 255,
                "overflow_header_or": row[5] if count > 4 else None,
                "overflow_short": bool(count > 4 and short & 8),
                "checksum_error": bool(flags & 32),
                "unexpected": bool(flags & 64),
                "possible_echo": bool(flags & 128),
                "byte": row[6]
                if flags & 127 == 16 and count == 1 and not row[2]
                else None,
            }
        )
    attempted = entries[0]["attempted"]
    first_off = entries[0]["byte"] == 0
    if entries[-1]["attempted"] != attempted or any(
        e["attempted"] != first_off for e in entries[1:-1]
    ):
        raise ValueError("inconsistent torque bracket")
    return entries, first_off and entries[-1]["byte"] == 0


def _settings_complete(parts):
    if len(parts) != 15 or any(p is None for p in parts):
        return False
    digest = 2166136261
    stopped = False
    for i, p in enumerate(parts):
        if p[15] != i or p[8:15] != parts[0][8:15]:
            return False
        windows, off = _settings_parse(p)
        if i and windows[0]["attempted"] == stopped:
            return False
        stopped = not off
        for byte in p[16:]:
            digest = ((digest ^ byte) * 16777619) & 0xFFFFFFFF
    return digest == int.from_bytes(parts[0][8:12], "little")


def decode(packet):
    if not isinstance(packet, (bytes, bytearray)):
        raise TypeError("expected bytes")
    rows, bracket = _settings_parse(packet)
    for address, row in zip(REGS, rows, strict=True):
        row["address"] = address
        if not bracket:
            row["byte"] = None
    return {
        "axis": IDS[packet[15]],
        "report_seq": int.from_bytes(packet[4:8], "little"),
        "elapsed_us": int.from_bytes(packet[12:15], "little"),
        "elapsed_saturated": packet[12:15] == b"\xff" * 3,
        "both_torque_reads_zero": bracket,
        "windows": rows,
        "atomic_words": False,
        "boot_only": True,
        "hardware_clearance": False,
    }


HOST = (
    "\n"
    + getsource(_settings_parse)
    + "\n"
    + getsource(_settings_complete)
    + """
_settings_cache=(None,)*15
def receive_boot_settings(raw):
    global _settings_cache
    from time import monotonic
    key=_boot_key()
    fb=controller.feedback
    receipt=getattr(controller,'rx_time',None)
    now=monotonic()
    if (not isinstance(raw,(bytes,bytearray,list)) or len(raw)!=216 or
        (isinstance(raw,list) and any(type(v) is not int or not 0<=v<=255 for v in raw))):
        _settings_cache=(None,)*15
        return
    p=bytes(raw)
    try:
        _settings_parse(p)
    except ValueError:
        _settings_cache=(None,)*15
        return
    if (not _reply_origin_fresh(now) or fb is None or int.from_bytes(p[4:8],'little')!=fb.seq
        or key!=_boot_key() or controller.feedback is not fb or controller.rx_time!=receipt):
        _settings_cache=(None,)*15
        return
    prev=_settings_cache
    if any(e and (e[0]!=key or e[2][8:15]!=p[8:15]) for e in prev):
        prev=(None,)*15
    idx=p[15]
    if prev[idx] and prev[idx][2][16:]!=p[16:]:
        _settings_cache=(None,)*15
        return
    _settings_cache=prev[:idx]+((key,now,p),)+prev[idx+1:]

def boot_settings_status():
    from time import monotonic
    now=monotonic()
    key=_boot_key()
    fb=controller.feedback
    snapshot=_settings_cache
    parts=[e[2] if e and e[0]==key and 0<=now-e[1]<=8 and fb is not None
           and (fb.seq-int.from_bytes(e[2][4:8],'little'))&0xffffffff < 0x80000000
           else None for e in snapshot]
    valid=_settings_complete(parts)
    if (key!=_boot_key() or not _reply_origin_fresh(monotonic()) or snapshot is not _settings_cache
        or (all(parts) and not valid)):
        parts=[None]*15
        valid=False
    return dict(boot_only=True,hardware_clearance=False,simultaneous=False,
                complete_transport=valid,packets=[p.hex() if p else None for p in parts])
"""
)


def transform(bus, sketch, host):
    def before(text, anchor, addition):
        if text.count(anchor) != 1 or addition in text:
            raise ValueError("Unexpected or previously modified diagnostic source")
        return text.replace(anchor, addition + anchor)

    if not all(
        token in sketch
        for token in (
            "const uint32_t bootReportSeq = snapshot.seq;",
            "const bool bootReportEligible = !(snapshot.flags & (2u|8u|16u));",
            "const unsigned originSlot =",
            "atomic_set(&surveyReady, 1);",
        )
    ):
        raise ValueError("requires DQE1 and DQO2")
    bus = before(bus, "static void parseServoRx() {", BUS)
    bus = before(
        bus,
        "          if (check != servoRxBuffer[3 + servoRxDataLen]) {",
        """          if (settingsWindow) {
            if (check != servoRxBuffer[3 + servoRxDataLen]) settingsWindow[0]|=32;
            else observeSettings(sid,dataLen);
            break;
          }
""",
    )
    sketch = before(sketch, "static void controlTask(void*, void*, void*) {", CAPTURE)
    sketch = before(
        sketch,
        "  uint32_t deadline = micros(), previous = deadline, seq = 0, lastCommandUs = 0;",
        STARTUP,
    )
    sketch = before(
        sketch, "    if (!poweredSnapshot && reports % 100 == 53) {", REPORT
    )
    host = before(host, "_boot_snapshot = None", HOST)
    host = before(
        host,
        "    'duck_boot_error': receive_boot_error,",
        "    'duck_boot_settings': receive_boot_settings,\n",
    )
    host = before(
        host,
        "ui.expose_api('GET', '/api/servo/boot-error', boot_error_status)",
        "ui.expose_api('GET', '/api/servo/boot-settings', boot_settings_status)\n",
    )
    compile(host, "main.py", "exec")
    return bus, sketch, host


def stage(root: Path):
    paths = [
        root / name
        for name in ("sketch/scs_bus.h", "sketch/sketch.ino", "host/main.py")
    ]
    result = transform(*(p.read_text() for p in paths))
    for p, text in zip(paths, result, strict=True):
        p.write_text(text)
