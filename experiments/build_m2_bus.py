"""Build-only, single-request firmware for the verified local MCU and servo map."""

import argparse
import json
import secrets
import subprocess
from pathlib import Path

from build_m2_local import FW, TOOLCHAIN, prepare, replace
from m2_local_bench import live_session


def build(folder, dest, hold, *, return_probe=False):
    if return_probe and hold:
        raise ValueError("incompatible commissioning modes")
    dest.mkdir(exist_ok=False)
    prepare(folder, dest)
    live_session(folder, dest)
    tag = secrets.randbelow(8000000) + 8000000
    info = {"hold_only": hold, "tag": tag}
    if return_probe:
        info["return_probe"] = True
    (dest / "build_id.json").write_text(json.dumps(info))
    sketch = dest / "sketch"
    header = sketch / "measured_seat_session.h"
    src = header.read_text().split("static m2local::Runtime localRuntime;")[0]
    src += (
        "#include <new>\n"
        + f"constexpr bool holdOnlyBuild={'true' if hold else 'false'};\nconstexpr uint32_t buildTag={tag};\n"
    )
    if return_probe:
        # Force the existing rejected-return branch at its first eligible
        # sample. This build can never qualify a hold or request a repeat.
        src = replace(
            src, "if(tilt>=tiltLimit-1.2f){", "if(true){ // early-return commissioning"
        )
    src += (FW / "m2_local_bus.h").read_text()
    header.write_text(src)
    bus = sketch / "scs_bus.h"
    code = replace(
        bus.read_text(),
        "static void scsWriteBuf(",
        "static uint32_t busShort=0;\nstatic void scsWriteBuf(",
    )
    code = replace(
        code,
        "Serial1.write(prefixFF ? wire : buf, nLen + 6 + prefixFF);",
        "if(Serial1.write(prefixFF ? wire : buf, nLen + 6 + prefixFF)!=size_t(nLen+6+prefixFF))++busShort;",
    )
    # Only the torque probe repeats an identical one-byte read. The next
    # transaction is a different ID or length. Never use this shortened
    # window for successive goal/gain reads of equal length on the same ID.
    code = replace(
        code,
        "    if (attempt + 1 == attempts) {\n      // Includes ordinary single-shot reads.",
        """    if (address == ADDR_TORQUE && length == 1 && attempts == 2) {
      const uint32_t probeStart = micros();
      do {
        parseServoRx();
        if (seen && (!attempt || micros()-probeStart >= 550)) return;
        k_sleep(K_USEC(100));
      } while (micros()-probeStart < 1100);
      parseServoRx();
      if (seen) return;
      continue;
    }
    if (attempt + 1 == attempts) {
      // Includes ordinary single-shot reads.""",
    )
    bus.write_text(code)
    ino = sketch / "sketch.ino"
    code = replace(ino.read_text(), '#include "measured_seat_session.h"', "")
    # Phase the two 100 Hz tasks once at boot while all motors are off.
    # A servo sweep takes about 3.3 ms. Starting 1.5 ms after an IMU
    # completion places the post-sweep snapshot near mid-period.
    code = replace(
        code,
        "  atomic_set(&settingsReady,1);",
        """  {
    const ImuSnapshot anchor = readImuSnapshot();
    if (anchor.seq && anchor.sample.ok) {
      const uint32_t age = micros() - anchor.sampleUs;
      if (age < 2u*TICK_US) {
        const uint32_t delayUs = (TICK_US + 1500u - age%TICK_US)%TICK_US;
        if (delayUs) k_sleep(K_USEC(delayUs));
      }
    }
  }
  atomic_set(&settingsReady,1);""",
    )
    marker = "static void controlTask(void*, void*, void*) {"
    code = replace(
        code,
        marker,
        '#include "measured_seat_session.h"\n'
        + marker
        + "\n  new (&duckbus::runtime) m2local::Runtime(holdOnlyBuild);",
    )
    code = replace(
        code,
        "cmd.mode == DISARM &&\n            !cmd.reserved",
        f"""(cmd.mode == DISARM || (cmd.mode==POSTURE_CYCLE &&
            cmd.target[0]=={tag}.f && (cmd.target[1]==1.f || cmd.target[1]==2.f) && cmd.ttlUs==75000u)) &&
            !cmd.reserved""",
    )
    code = replace(
        code,
        "if (valid) { latest = cmd;",
        "if (valid && !(pending && latest.mode==DISARM && cmd.mode!=DISARM)) { latest = cmd;",
    )
    code = replace(
        code,
        'provideRoute("duck_m2_read", readLocalResult);',
        'provideRoute("duck_m2_read", duckbus::readResult);',
    )
    code = replace(
        code, "  BenchMotionGuard guard;\n  MeasuredSeatSession measuredSeat;", ""
    )
    code = replace(
        code,
        "if (measuredSeat.engaged() && (gotCal || gotServo)) {\n      measuredSeat.fail();",
        "if (duckbus::begun && !duckbus::done && (gotCal || gotServo)) {\n      duckbus::trip(62);",
    )
    code = replace(code, "!measuredSeat.engaged()", "!duckbus::begun")
    lo = code.index("    if (enabled && (!inputsOK")
    hi = code.index("    drainServoRx();", lo)
    code = (
        code[:lo]
        + """    if(got && cmd.mode==DISARM){
      setTorqueEnable(false); enabled=false;
      if(duckbus::begun && !duckbus::done)duckbus::trip(50);
    }
    if(got){acceptedSeq=cmd.seq;haveCommand=true;lastCommandUs=start;}
    if(duckbus::drive && (!inputsOK || period>20000u || !duckbus::runtime.watchdog(micros()))){
      duckbus::trip(64);enabled=false;
    }
"""
        + code[hi:]
    )
    lo = code.index("    localObserve(s,")
    hi = code.index("    s.workUs =", lo)
    code = (
        code[:lo]
        + """    duckbus::step(s,inputsOK && !busTaken && !gotCal && !gotServo && publishImuOk &&
        voltage.servoMask==0x7fff && !abnormalStateReply && !servoReplyDetail.invalidPositionMask,
        got,cmd,servoWrites);
    enabled=duckbus::drive;timedOut=duckbus::reason!=0;
"""
        + code[hi:]
    )
    code = replace(
        code,
        "diagnostic.seatFailure = measuredSeat.lastFailure;",
        "diagnostic.seatFailure = duckbus::reason;",
    )
    code = replace(
        code,
        "diagnostic.seatObserved = measuredSeat.observed;",
        "diagnostic.seatObserved = duckbus::words[15];",
    )
    code = code.replace("measuredSeat.postureStatus()", "duckbus::phase")
    if "measuredSeat." in code or "guard." in code.replace("bench_motion_guard.h", ""):
        raise ValueError("legacy dispatcher left")
    ino.write_text(code)
    subprocess.run(
        [
            TOOLCHAIN / "arduino-cli",
            "compile",
            "--profile",
            "default",
            "--config-file",
            TOOLCHAIN / "cli.yaml",
            "--build-path",
            dest / "build",
            sketch,
        ],
        check=True,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("dest", type=Path)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--series", action="store_true")
    mode.add_argument(
        "--return-probe",
        action="store_true",
        help="Exercise early descent once before full extension, never count as a cycle",
    )
    args = ap.parse_args()
    build(
        args.folder,
        args.dest.resolve(),
        not (args.series or args.return_probe),
        return_probe=args.return_probe,
    )
