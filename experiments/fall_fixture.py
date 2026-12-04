"""Test-only body entry point: inject a persistent side-down IMU after the test trigger."""

import os
from pathlib import Path

from mjlab_microduck.sim import body_server

marker = Path(os.environ["DUCK_RUNTIME_DIR"]) / "inject-side-down"
read_sensors = body_server.Body.sensors


def sensors(body):
    frame = read_sensors(body)
    if marker.exists():
        frame["imu"] = {
            "gravity": [0.0, -1.0, 0.0],
            "quat": [2**-0.5, 2**-0.5, 0.0, 0.0],
            "gyro": [0.0, 0.0, 0.0],
        }
    return frame


if __name__ == "__main__":
    body_server.Body.sensors = sensors
    body_server.main()
