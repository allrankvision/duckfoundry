"""Pair ERROR with HD-1910 register 65 inside one checksum-verified reply."""
from m2_boot_survey import overlay

DECL = """
struct StatusSurvey {
  uint32_t seq, complete, incomplete, alarms, mismatch, lastSeq;
  uint16_t valid, alarmMask;
  uint8_t error[15], status[15], voltage[15], temp[15], liveTemp[15], liveVoltage[15];
};
static_assert(sizeof(StatusSurvey) == 120, "status survey ABI");
static_assert(ADDR_PRESENT == 56 && ADDR_VOLTAGE == 62 && NUM_MOTORS == 15, "HD-1910");
static StatusSurvey survey = {}, surveySnapshot = {};
static uint16_t pairValid = 0;
static uint8_t pairError[15], pairStatus[15];
"""

PAIR = """
          if (stateReply && dataLen == 12) {
            // 5..14 correspond to registers 56..65. Preserve both sources.
            pairValid |= 1u << idx;
            pairError[idx] = servoRxBuffer[4];
            pairStatus[idx] = servoRxBuffer[14];
            survey.liveTemp[idx] = servoRxBuffer[12];
            survey.liveVoltage[idx] = servoRxBuffer[11];
            if (pairStatus[idx]) abnormalStateReply = true;
          }
"""

LATCH = """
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
      for (unsigned i = 0; i < 15; ++i) {
        survey.error[i] = servoReplyDetail.error[i];
        survey.status[i] = pairValid & (1u<<i) ? pairStatus[i] : 255;
        survey.voltage[i] = survey.liveVoltage[i];
        survey.temp[i] = survey.liveTemp[i];
        // Any alarm source must stop motion, even with a clear header.
        servoReplyDetail.error[i] |= pairStatus[i];
      }
    }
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
    if isinstance(raw, (list, bytes, bytearray)) and len(raw) == 120:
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
    if len(packet) != 120:
        raise ValueError("Bad status pair size")
    seq, complete, incomplete, alarms, mismatch, last, valid, mask = struct.unpack_from('<6I2H', packet)
    if (valid | mask) & ~32767:
        raise ValueError("Bad status pair")
    return dict(seq=seq, complete=complete, incomplete=incomplete, alarms=alarms,
                mismatch=mismatch, last=last, valid=valid, alarm_mask=mask,
                **{name:list(packet[28+i*15:43+i*15]) for i,name in enumerate(
                   ['header','status','alarm_voltage','alarm_temp','temp','voltage'])})
