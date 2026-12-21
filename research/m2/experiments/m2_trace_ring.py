"""Offline, in-memory C3 trace storage. Single writer at a time under controller lock.

No GC settings, transport, file I/O or changes to policy inputs. Only immutable
snapshots in the four known shadow shapes are packed. Other rows pass through.
"""

import struct
from collections import deque


class Shape:
    def __init__(self, kind, **fields):
        self.kind = kind
        self.fields = tuple(fields.items())
        self.keys = ("kind", *fields)
        self.binary = struct.Struct(
            "<B"
            + "".join(
                "Q"
                if spec is int
                else "?"
                if spec is bool
                else str(spec[1]) + ("d" if spec[2] is float else "B")
                if type(spec) is tuple and len(spec) == 3
                else ""
                for _, spec in self.fields
            )
        )

    def pack(self, code, row):
        if tuple(row) != self.keys:
            return row
        values = [code]
        for key, spec in self.fields:
            value = row[key]
            if spec is int or spec is bool:
                if type(value) is not spec:
                    return row
                values.append(value)
            elif type(spec) is tuple and len(spec) == 3:
                container, count, scalar = spec
                if type(value) is not container or len(value) != count:
                    return row
                for item in value:
                    if type(item) is not scalar:
                        return row
                values.extend(value)
            elif type(value) is not type(spec) or value != spec:
                return row
        try:
            return self.binary.pack(*values)
        except struct.error:
            # Out of range, e.g. a new diagnostic field width.
            return row

    def unpack(self, blob):
        values = self.binary.unpack(blob)
        out = {"kind": self.kind}
        pos = 1
        for key, spec in self.fields:
            if spec is int or spec is bool:
                out[key] = values[pos]
                pos += 1
            elif type(spec) is tuple and len(spec) == 3:
                container, count, _ = spec
                out[key] = container(values[pos : pos + count])
                pos += count
            else:
                out[key] = spec
        return out


LAYOUTS = (
    Shape(
        "feedback",
        ns=int,
        epoch=int,
        seq=int,
        sample_us=int,
        imu_us=int,
        command_seq=int,
        targets=(tuple, 15, float),
        angles=(tuple, 15, float),
        mask=int,
        enabled=bool,
        imu_ok=bool,
        knee_load_raw=(None, None),
        rx_ns=int,
        imu_acc_ms2=(tuple, 3, float),
        imu_gyro_dps=(tuple, 3, float),
        fused_gravity=(list, 3, float),
        gyro_corrected=(list, 3, float),
        posture_status=int,
        watchdog=bool,
        servo_errors=(list, 15, int),
    ),
    Shape("tick", cycle=int, ns=int, mode="shadow", epoch=int),
    Shape(
        "inference",
        cycle=int,
        ns=int,
        source_seq=int,
        model="xgoduck_walk.onnx",
        obs=(list, 61, float),
        raw_action=(list, 14, float),
        filtered_action=(list, 14, float),
        policy_targets=(list, 15, float),
    ),
    Shape(
        "submit",
        cycle=int,
        ns=int,
        epoch=int,
        command_seq=int,
        command_mode=int,
        source_seq=int,
        target=(list, 15, float),
    ),
)
CODES = {shape.kind: i for i, shape in enumerate(LAYOUTS)}


def pack(row):
    if type(row) is not dict:
        raise TypeError("expected a controller event")
    kind = row.get("kind")
    code = CODES.get(kind) if type(kind) is str else None
    return row if code is None else LAYOUTS[code].pack(code, row)


def unpack(stored):
    return LAYOUTS[stored[0]].unpack(stored) if type(stored) is bytes else stored


class Ring:
    """Append-only controller trace. Audit readers consume snapshots after use."""

    def __init__(self, original):
        if original.maxlen != 6000 or original:
            raise ValueError("install on empty C3 trace before starting workers")
        self._data = deque(maxlen=original.maxlen)
        self._latest = None

    def append(self, row):
        self._data.append(pack(row))
        # Both hot-path readers refer to the event they just appended.
        self._latest = row

    @property
    def maxlen(self):
        return self._data.maxlen

    def __len__(self):
        return len(self._data)

    def __getitem__(self, index):
        if index == -1 and self._data:
            return self._latest
        return unpack(self._data[index])

    def __iter__(self):
        return map(unpack, self._data)

    def __reversed__(self):
        return map(unpack, reversed(self._data))
