"""Fault 16 cleanup schedule, host simulation only."""
from pathlib import Path

from m2_short_recovery import variant
from m2_tx_review import checked


def split_headers(fw: Path, dest: Path):
    """Keep reporting faults and requesting off on each tick before rollback."""
    runtime = checked(fw / "m2_local_runtime.h",
                      "ba6bc335ad64cc9787a1ed89d90ad2480035663801c8bb198c130516891fd759")
    bus = variant(fw / "m2_local_bus.h")
    runtime = runtime.replace("uint16_t (&raw)[15]){",
                              "uint16_t (&raw)[15],bool waitForOff){")
    runtime = runtime.replace("if(!powered)tx=gains_.next",
                              "if(!powered && !waitForOff)tx=gains_.next")
    bus = bus.replace("runtime.consume(micros(),drive,tx,raw)",
                      "runtime.consume(micros(),drive,tx,raw,reason==16 && offChannel<15)")
    if runtime.count("waitForOff") != 2 or bus.count("reason==16 && offChannel<15") != 1:
        raise ValueError("unrecognized runtime")
    guard = '#if !defined(M2_OFFLINE_REPLAY) || defined(ARDUINO)\n#error "Host only"\n#endif\n'
    (dest / "m2_local_runtime.h").write_text(guard + runtime)
    (dest / "m2_local_bus.h").write_text(bus)
