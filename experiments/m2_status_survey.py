"""Collect ERROR and HD-1910 register 65 from verified state replies.

With duplicates the latched header can include bits from other replies.
Use the same-window DQO2 common mask to check for bits in one full reply.
"""
from m2_boot_survey import overlay

DECL = """
struct StatusSurvey {
  uint32_t seq, complete, incomplete, alarms, mismatch, lastSeq;
  uint16_t valid, alarmMask;
  uint8_t error[15], status[15], voltage[15], temp[15], liveTemp[15], liveVoltage[15];
  uint16_t alarmValid, alarmDuty[15], previousDuty[15], previousValid, version;
};
static_assert(sizeof(StatusSurvey) == 184, "status survey ABI");
static_assert(ADDR_PRESENT == 56 && ADDR_VOLTAGE == 62 && NUM_MOTORS == 15, "HD-1910");
static StatusSurvey survey = {}, surveySnapshot = {};
static uint16_t pairValid = 0, lastValid = 0;
static uint16_t dutyWord[15], lastDuty[15];
static uint8_t pairError[15], pairStatus[15];
"""

PAIR = """
          if (stateReply && dataLen == 12) {
            // 5..14 correspond to registers 56..65. Preserve both sources.
            pairValid |= 1u << idx;
            pairError[idx] = servoRxBuffer[4];
            pairStatus[idx] = servoRxBuffer[14];
            // Raw register 60 is PWM (bit 10 direction), not a force estimate.
            dutyWord[idx] = uint16_t(hostWord(servoRxBuffer[9], servoRxBuffer[10]));
            survey.liveTemp[idx] = servoRxBuffer[12];
            survey.liveVoltage[idx] = servoRxBuffer[11];
            if (pairStatus[idx]) abnormalStateReply = true;
          }
"""

LATCH = """
    survey.version = 2;
    const bool continuous = uint32_t(s.seq - survey.seq) == 1;
    survey.seq = s.seq;
    survey.valid = pairValid;
    if (pairValid == 0x7fff && servoRxMask == 0x7fff) ++survey.complete;
    else ++survey.incomplete;
    uint16_t faultMask = 0;
    for (unsigned i = 0; i < 15; ++i) {
      if (servoReplyDetail.error[i] || pairStatus[i]) faultMask |= 1u << i;
      if ((pairValid & (1u << i)) && pairError[i] != pairStatus[i]) ++survey.mismatch;
    }
    if (faultMask) {
      ++survey.alarms;
      survey.lastSeq = s.seq;
      survey.alarmMask = faultMask;
      survey.alarmValid = pairValid;
      survey.previousValid = continuous ? lastValid : 0;
      for (unsigned i = 0; i < 15; ++i) {
        survey.alarmDuty[i] = pairValid & (1u<<i) ? dutyWord[i] : 0xffff;
        survey.previousDuty[i] = survey.previousValid & (1u<<i) ? lastDuty[i] : 0xffff;
        survey.error[i] = servoReplyDetail.error[i];
        survey.status[i] = pairValid & (1u<<i) ? pairStatus[i] : 255;
        survey.voltage[i] = survey.liveVoltage[i];
        survey.temp[i] = survey.liveTemp[i];
        // Any alarm source must stop motion, even with a clear header.
        servoReplyDetail.error[i] |= pairStatus[i];
      }
    }
    lastValid = pairValid;
    memcpy(lastDuty, dutyWord, sizeof(lastDuty));
"""

SEND = """
    if (!poweredSnapshot && reports % 100 == 53) {
      MsgPack::bin_t<uint8_t> payload;
      payload.resize(sizeof(paired));
      memcpy(payload.data(), &paired, sizeof(paired));
      if (!Bridge.tryNotify("duck_pair", payload)) atomic_inc(&notifyDrops);
    }
"""

HOST = '''
_pair = None
def receive_pair(raw):
    global _pair
    if isinstance(raw, (list, bytes, bytearray)) and len(raw) in (184, 200):
        _pair = bytes(raw).hex()

def status_pair():
    return dict(off_snapshot=True, packet=_pair)
'''


def replace(path, changes):
    src = path.read_text()
    for old, new in changes:
        if src.count(old) != 1:
            raise ValueError(old)
        src = src.replace(old, new)
    path.write_text(src)


def stage_sketch(sketch):
    bus = sketch/'scs_bus.h'
    overlay(bus, [('static void beginStateRead() {', DECL),
                  ('  kneeLoadMask = 0;', '''  pairValid = 0;
  memset(pairStatus, 0, 15);
  memset(survey.liveVoltage, 0, 15);
  memset(survey.liveTemp, 0, 15);
'''),('          if (stateReply && servoRxBuffer[4] != 0) {', PAIR)])
    replace(bus, [
        ('readAllRegisters(ADDR_PRESENT, PRESENT_LEN);', 'readAllRegisters(ADDR_PRESENT, 10);'),
        ('stateReply && dataLen != 8 && dataLen != 9','stateReply && dataLen != 12'),
        ('if (dataLen != 8 && dataLen != 9) break;', 'if (stateReply ? dataLen != 12 : (dataLen != 8 && dataLen != 9)) break;'),
        ('if (dataLen == 9 && idx >= 0)', 'if ((dataLen == 9 || dataLen == 12) && idx >= 0)'),
        ('dataLen == 9 ? servoRxBuffer', '(dataLen == 9 || dataLen == 12) ? servoRxBuffer')])
    overlay(sketch/'sketch.ino', [
        ('    s.reportDrops = reportDrops; snapshot = s;', LATCH+'    surveySnapshot = survey;\n'),
        ('    const bool poweredSnapshot =', '    const StatusSurvey paired = surveySnapshot;\n'),
        ('    const bool wantRaw =', SEND)])


def stage_host(main):
    overlay(main, [('bridge_recovery = BridgeRecovery(controller, {', HOST),
                   ("    'duck_voltage': controller.receive_voltage,", "    'duck_pair': receive_pair,\n"),
                   ("ui.expose_api('GET', '/api/version', app_version)",
                    "ui.expose_api('GET', '/api/servo/status-pair', status_pair)\n")])


def decode(packet):
    import struct
    if len(packet) not in (120, 184, 200, 228):
        raise ValueError("Bad status pair size")
    seq, complete, incomplete, alarms, mismatch, last, valid, mask = struct.unpack_from('<6I2H', packet)
    if (valid | mask) & ~32767:
        raise ValueError("Bad status pair")
    extra = {}
    if len(packet) in (184, 200, 228):
        valid_at_alarm, *words, prior_valid, version = struct.unpack_from('<33H', packet, 118)
        if version != {184:2, 200:3, 228:4}[len(packet)] or (valid_at_alarm | prior_valid) & ~32767:
            raise ValueError("Bad duty snapshot")
        def selected(values, bits):
            return [word if (bits & (1 << i)) else None for i, word in enumerate(values)]
        extra = dict(version=version, alarm_valid=valid_at_alarm, previous_valid=prior_valid,
                     alarm_duty_raw=selected(words[:15], valid_at_alarm),
                     previous_duty_raw=selected(words[15:], prior_valid))
    if len(packet) >= 200:
        skipped, offline, rejected, last_rejected = struct.unpack_from("<4I", packet, 184)
        extra["delivery"] = dict(skipped=skipped, offline=offline, rejected=rejected,
                                 last_rejected=last_rejected)
    if len(packet) == 228:
        keys = ("write_lock", "link_lock", "capacity", "session", "short_write", "attempted", "recovered")
        extra["delivery"].update(zip(keys,struct.unpack_from("<7I",packet,200)))
    return dict(**extra, seq=seq, complete=complete, incomplete=incomplete, alarms=alarms,
                mismatch=mismatch, last=last, valid=valid, alarm_mask=mask,
                **{name:list(packet[28+i*15:43+i*15]) for i,name in enumerate(
                   ['header','status','alarm_voltage','alarm_temp','temp','voltage'])})


# Report-thread counters only. No extra bus reads, queue retries or motion requests.
TRANSPORT = """
struct StateDelivery {
  uint32_t skipped, offline, rejected, lastRejected;
};
static_assert(sizeof(StateDelivery) == 16, "delivery ABI");
"""


def stage_transport(sketch):
    """Optional v3 extension to the unloaded pair packet. Run after stage_sketch."""
    replace(sketch/'sketch.ino', [
        ('static void reportTask(void*, void*, void*) {',
         TRANSPORT + '''static void reportTask(void*, void*, void*) {
  StateDelivery delivery = {};
  uint32_t lastSeen = 0;
  bool seen = false;'''),
        ('''    if (!bridgeSessionReady()) continue;
    if (!Bridge.tryNotify("duck_state", bytes)) { atomic_inc(&notifyDrops); continue; }''',
         '''    const uint32_t step = paired.seq - lastSeen;
    if (seen && step > 1 && step < 0x80000000u) delivery.skipped += step - 1;
    lastSeen = paired.seq;
    seen = true;
    if (!bridgeSessionReady()) { ++delivery.offline; continue; }
    if (!Bridge.tryNotify("duck_state", bytes)) {
      ++delivery.rejected;
      delivery.lastRejected = paired.seq;
      atomic_inc(&notifyDrops);
      continue;
    }'''),
        ('''      payload.resize(sizeof(paired));
      memcpy(payload.data(), &paired, sizeof(paired));''',
         '''      payload.resize(sizeof(paired) + sizeof(delivery));
      memcpy(payload.data(), &paired, sizeof(paired));
      payload.data()[offsetof(StatusSurvey, version)] = 3;
      memcpy(payload.data() + sizeof(paired), &delivery, sizeof(delivery));''')])
