"""Offline HD-1910 boot unload bits. No assertion of live state or power isolation.

The caller must establish same-boot provenance separately. DQB1 has no
boot ID. DQE1 reports reply quality per read window, not packet identity.
Layout pinned to the archived survey with registers 40,0,1,3,4,13,14,15,
18,19,20,62,63,65. Memory table v2026.12.02 section 3.3.
"""

import argparse
import json
import struct
from pathlib import Path

AXES = (*range(10, 15), *range(20, 25), *range(30, 35))
BITS = ("voltage", "magnetic_encoder", "temperature", "current")


def packet(envelope, magic, size):
    if (
        not isinstance(envelope, dict)
        or envelope.get("boot_only") is not True
        or not isinstance(envelope.get("packet"), str)
    ):
        raise ValueError("expected boot cache")
    data = bytes.fromhex(envelope["packet"])
    if len(data) != size or not data.startswith(magic):
        raise ValueError("unexpected packet")
    return data


def inspect(boot, errors):
    values = packet(boot, b"DQB1", 244)
    headers = packet(errors, b"DQE1", 218)
    axes = {}
    for i, axis in enumerate(AXES):
        (
            mask,
            torque,
            major,
            minor,
            model,
            variant,
            _,
            _,
            _,
            _,
            unload,
            led,
            _,
            _,
            status,
        ) = struct.unpack_from("<H14B", values, 4 + 16 * i)
        observed = struct.unpack_from("<4H6B", headers, 8 + 14 * i)
        if (
            mask != 0x3FFF
            or observed != (0x3FFF, 0x3FFF, 0, 0, 0, 0, 0, 0, 0, 0)
            or torque
            or status
        ):
            raise ValueError(
                f"axis {axis}: incomplete, ambiguous or non-idle boot evidence"
            )
        if (major, minor, model, variant) != (3, 46, 10, 31) or unload & ~15:
            raise ValueError(
                f"axis {axis}: unreviewed firmware, model or reserved bits"
            )
        axes[axis] = {
            "unload_mask": unload,
            "led_mask": led,
            "unload_conditions": [
                name for j, name in enumerate(BITS) if unload & (1 << j)
            ],
        }
    return {
        "axes": axes,
        "report_seq": int.from_bytes(headers[4:8], "little"),
        "independent_stop_verified": False,
        "hardware_clearance": False,
        "boot_only": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    root = parser.parse_args().cache

    def load(name):
        return json.loads((root / name).read_text())["raw"]

    print(json.dumps(inspect(load("boot.json"), load("errors.json")), indent=2))
