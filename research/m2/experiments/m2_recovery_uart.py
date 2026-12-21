"""Local host replay of archived register parser + isolated fault cleanup calls."""
import subprocess
import tempfile
from pathlib import Path

from m2_short_recovery import variant
from m2_tx_review import YAW, checked, extract


# Only in the isolated recovery harness. Drain, send once, and keep observing
# until the end of the first window, even after an apparent success.
WINDOW = """
  drainServoRx();
  seen=false;
  if(attempts!=2 || !((address==ADDR_TORQUE && length==1) ||
                      (address==ADDR_TEMP_KP && length==2)))return;
  windowBytes=0;
  uint32_t before=busShort;
  const uint8_t data[]={address,length};
  scsWriteBuf(id,2,data,sizeof data,true);
  Serial1.flush();
  const uint32_t start=micros(),limit=length==1?1100:1500;
  while(micros()-start<limit){
    parseServoRx();
    k_sleep(K_USEC(100));
  }
  parseServoRx();
  seen=seen && windowBytes==unsigned(length+6) && busShort==before &&
       micros()-start==limit;
}
"""


def replay(adapter, *, bounded=False, continuous=False, remaining=False):
    if (continuous or remaining) and not bounded:
        raise ValueError("continuous scenarios use single requests")
    bus = checked(YAW / "scs_bus.h",
                  "d9534f4c65f719a70e44decdfed8197d61bae1088cd18fe9171aa25a5d7f7029")
    local = variant(Path(adapter))
    uart = "\n".join([
        extract(bus, "static void packWordLE", "static int16_t hostWord"),
        extract(bus, "static void scsWriteBuf", "static void syncWriteGoalsFromDesPos"),
        extract(bus, "static uint16_t servoRxMask", "static int motorIndexById"),
        extract(bus, "static int16_t hostWord", "static uint16_t satPos"),
        extract(bus, "static void resetServoParser", "static bool servoCalibrateChecked"),
        extract(bus, "static void readRegister(", "static bool pingServo("),
        extract(bus, "static bool readServoGains(", "static bool readServoProtection("),
        extract(local, "static bool torque(int", "static void output("),
        extract(local, "static unsigned sweep=", "static bool pendingStop()"),
    ])
    if bounded:
        start = uart.index("{", uart.index("static void readRegister("))
        end = uart.index("static bool readServoPresent", start)
        window = WINDOW
        if remaining:
            window = window.replace("    k_sleep(K_USEC(100));", """
    const uint32_t elapsed=micros()-start;
    if(elapsed>=limit)break;
    const uint32_t left=limit-elapsed;
    k_sleep(K_USEC(left<100?left:100));""")
        uart = uart[:start + 1] + window + uart[end:]
        byte = "uint8_t res = (uint8_t)Serial1.read();"
        if uart.count(byte) != 1:
            raise ValueError("parser changed")
        uart = "static unsigned windowBytes;\n" + uart.replace(byte, byte + " ++windowBytes;")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for name, digest in [
            ("duck_config.h", "d533b5033f286848dfd5ce99b551ef2d0f53c38b956331729c7e6c7027756f4f"),
            ("protocol.h", "9e841b271ed727c951a69cb4503ae0962f655f0cc40fbd1031b1ecd9c0bb918e"),
        ]:
            (root / name).write_text(checked(YAW / name, digest))
        (root / "Arduino.h").write_text("#include <stdint.h>\n")
        (root / "pinned.h").write_text(uart)
        exe = root / "probe"
        subprocess.run(["clang++", "-std=c++17", "-I", temp,
                        *(["-DM2_CONTINUOUS"] if continuous else []),
                        str(Path(__file__).with_name("verify_m2_recovery_uart.cpp")),
                        "-o", str(exe)], check=True)
        return subprocess.check_output([str(exe)], text=True)


if __name__ == "__main__":
    import sys
    print(replay(sys.argv[1], bounded="--bounded" in sys.argv[2:],
                 continuous="--continuous" in sys.argv[2:],
                 remaining="--remaining" in sys.argv[2:]), end="")
