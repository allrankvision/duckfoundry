"""Stage an HD-1910 read-only boot inventory in a disposable UNO Q build."""
from pathlib import Path

MCU = """
// HD-1910 immutable boot snapshot. Zero validity bit means unknown.
static uint8_t surveyBytes[4 + 15 * 16] = {'D','Q','B','1'};
static atomic_t surveyReady = ATOMIC_INIT(0);
static void captureBootSurvey() {
  constexpr uint8_t regs[] = {40,0,1,3,4,13,14,15,18,19,20,62,63,65};
  static_assert(sizeof(regs) == 14 && NUM_MOTORS == 15, "inventory schema");
  for (unsigned i = 0; i < NUM_MOTORS; ++i) {
    uint8_t *row = surveyBytes + 4 + 16*i;
    for (unsigned j = 0; j < sizeof(regs); ++j) {
      uint8_t value = 0;
      const bool seen = readServoByte(MOTOR_IDS[i], regs[j], value, 2);
      if (seen) {
        row[j/8] |= 1u << (j%8);
        row[2+j] = value;
      }
      if (j == 0 && (!seen || value != 0)) break;
    }
  }
  atomic_set(&surveyReady, 1);
}
"""

REPORT = """
    if (atomic_get(&surveyReady) && !poweredSnapshot && (reports % 500) == 47) {
        MsgPack::bin_t<uint8_t> boot;
        boot.resize(sizeof(surveyBytes));
        memcpy(boot.data(), surveyBytes, sizeof(surveyBytes));
        if (!Bridge.tryNotify("duck_boot_survey", boot)) atomic_inc(&notifyDrops);
      }
"""

HOST = '''
_boot_snapshot = None
def receive_boot_survey(raw):
    global _boot_snapshot
    if isinstance(raw, (bytes, bytearray, list)) and len(raw) == 244 and bytes(raw[:4]) == b'DQB1':
        _boot_snapshot = bytes(raw).hex()

def boot_survey():
    return dict(boot_only=True, packet=_boot_snapshot)
'''

FIELDS = ("torque", "fw_major", "fw_minor", "model_major", "model_minor",
          "temperature_limit_c", "max_decivolts", "min_decivolts", "phase",
          "unload", "led", "decivolts", "temperature_c", "status")
IDS = (10,11,12,13,14,20,21,22,23,24,30,31,32,33,34)


def decode(packet):
    if len(packet) != 244 or packet[:4] != b"DQB1":
        raise ValueError("Invalid boot survey")
    rows = {}
    for i, motor in enumerate(IDS):
        row = packet[4+16*i:20+16*i]
        mask = int.from_bytes(row[:2], 'little')
        if mask >> len(FIELDS):
            raise ValueError("Unexpected validity bits")
        rows[motor] = {name: row[2+j] if mask & (1 << j) else None
                       for j, name in enumerate(FIELDS)}
    return rows


def overlay(path: Path, changes):
    text = path.read_text()
    for marker, prefix in changes:
        if text.count(marker) != 1:
            raise ValueError(f"Missing or ambiguous anchor {marker!r}")
        text = text.replace(marker, prefix + marker)
    path.write_text(text)


def stage_sketch(path):
    overlay(path, [
        ("static void controlTask(void*, void*, void*) {", MCU),
        ("  uint32_t deadline = micros(), previous = deadline, seq = 0, lastCommandUs = 0;",
         "  captureBootSurvey();\n"),
        ("    const bool reportEdge = sendEdgeVoltage;", "    const bool poweredSnapshot = (snapshot.flags & 2u) != 0;\n"),
        ("    const bool wantRaw = rawEveryTick || ((reports % 20) == 0);", REPORT)])


def stage_host(path):
    overlay(path, [
        ("bridge_recovery = BridgeRecovery(controller, {", HOST),
        ("    'duck_voltage': controller.receive_voltage,", "    'duck_boot_survey': receive_boot_survey,\n"),
        ("ui.expose_api('GET', '/api/version', app_version)",
         "ui.expose_api('GET', '/api/servo/boot-survey', boot_survey)\n")])


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    snapshot = json.loads(args.snapshot.read_text())
    if not snapshot.get("boot_only") or not snapshot.get("packet"):
        parser.error("No boot snapshot received")
    print(json.dumps(decode(bytes.fromhex(snapshot["packet"])), indent=2))
