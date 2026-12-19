"""Inspect a single saved outgoing HD-1910 position packet.

A packet describes the addressed bytes only. It does not prove delivery,
register state, effective current, physical motion, or cause of an alarm.
Only the position layouts seen in this project are supported. Capture tools
must identify direction and frame boundaries independently.
"""

from m2_boot_survey import IDS


def inspect_position(packet):
    if type(packet) is not bytes or packet[:2] != b"\xff\xff":
        raise ValueError("framing")
    start = 3 if packet[:3] == b"\xff\xff\xff" else 2
    body = packet[start:]
    if len(body) < 7 or len(body) != body[1] + 2 or sum(body) % 256 != 255:
        raise ValueError("length_or_checksum")
    target, opcode, address = body[0], body[2], body[3]
    if address != 42:
        raise ValueError("not_position")
    if opcode == 3 and target in IDS:
        values = [body[4:-1]]
        width = len(values[0])
        operation = "single"
    elif opcode == 0x83 and target == 254:
        width = body[4]
        data = body[5:-1]
        if len(data) != len(IDS) * (1 + width) or list(data[:: width + 1]) != list(IDS):
            raise ValueError("synchronous_inventory")
        values = [data[i + 1 : i + 1 + width] for i in range(0, len(data), width + 1)]
        operation = "synchronous"
    else:
        raise ValueError("unrecognized_writer")
    if width not in (2, 6):
        raise ValueError("unknown_width")
    return {
        "operation": operation,
        "axes": len(values),
        "address_span": [address, address + width - 1],
        "covers_44_47": width == 6,
        "zero_pairs_44_45": sum(v[2:4] == bytes(2) for v in values)
        if width == 6
        else None,
        "zero_pairs_46_47": sum(v[4:6] == bytes(2) for v in values)
        if width == 6
        else None,
        "delivery_verified": False,
        "effective_current": None,
        "hardware_clearance": False,
    }
