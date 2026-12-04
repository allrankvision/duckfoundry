"""Read one simulated head-camera frame; keep expensive inference off the control loop."""

import io
import socket
import struct

import numpy as np
from PIL import Image


def snapshot(port):
    with (
        socket.create_connection(("127.0.0.1", port), timeout=2) as link,
        link.makefile("rb") as frames,
    ):
        (size,) = struct.unpack("<I", frames.read(4))
        if size != 640 * 360 * 2:
            raise ValueError("相机帧尺寸不符")
        pairs = (
            np.frombuffer(frames.read(size), np.uint8)
            .reshape(360, 320, 4)
            .astype(float)
        )
    y = pairs[:, :, [1, 3]].reshape(360, 640)
    u = np.repeat(pairs[:, :, 0] - 128, 2, axis=1)
    v = np.repeat(pairs[:, :, 2] - 128, 2, axis=1)
    rgb = np.stack(
        (y + 1.402 * v, y - 0.344136 * u - 0.714136 * v, y + 1.772 * u), axis=-1
    )
    out = io.BytesIO()
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).rotate(
        -90, expand=True
    ).save(out, "JPEG")
    return out.getvalue()
