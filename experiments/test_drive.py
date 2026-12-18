"""Check direction and automatic stop against the same poses used by the 3D view."""

import json
import math
import sys
import time
from urllib.request import Request, urlopen


def run(url):
    base, token = url.strip().split("/#")
    headers = {"Authorization": "Bearer " + token}
    generation = None

    def command(name):
        nonlocal generation
        payload = json.dumps(dict(command=name, generation=generation)).encode()
        with urlopen(
            Request(base + "/command", data=payload, headers=headers), timeout=4
        ) as r:
            state = json.load(r)
        generation = state["generation"]
        return state

    def pose():
        with urlopen(Request(base + "/poses", headers=headers), timeout=3) as stream:
            stream.readline()
            state = json.loads(stream.readline())
        w, x, y, z = state["quat"]
        return (
            *state["trunk"][:2],
            math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)),
        )

    command("status")
    try:
        for direction in ("backward", "left", "right", "forward"):
            x, y, heading = pose()
            assert command(direction)["mode"] == "manual"
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                time.sleep(0.15)
                state = command("status")
                if state["mode"] == "paused":
                    break
            assert (
                state["mode"] == "paused"
                and max(map(abs, state["telemetry"]["applied"])) < 0.001
            )
            end_x, end_y, end_heading = pose()
            distance = (end_x - x) * math.cos(heading) + (end_y - y) * math.sin(heading)
            turn = math.remainder(end_heading - heading, 2 * math.pi)
            print(
                direction, round(distance, 3), round(math.degrees(turn), 1), flush=True
            )
            assert {
                "backward": distance < -0.025,
                "forward": distance > 0.025,
                "left": turn > 0.1,
                "right": turn < -0.1,
            }[direction]
    finally:
        command("pause")


if __name__ == "__main__":
    with open(sys.argv[1]) as log:
        run(next(line for line in log if line.startswith("http://")))
