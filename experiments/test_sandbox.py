"""Exercise a fresh phone session using its published URL and the browser's own APIs."""

import argparse
import json
import math
import time
from urllib.request import Request, urlopen


def exercise(url):
    base, token = url.split("/#")
    headers = {"Authorization": "Bearer " + token}
    generation = None

    def command(name):
        nonlocal generation
        data = json.dumps(dict(command=name, generation=generation)).encode()
        with urlopen(
            Request(base + "/command", data=data, headers=headers), timeout=4
        ) as reply:
            state = json.load(reply)
        generation = state["generation"]
        return state

    with urlopen(Request(base + "/poses", headers=headers), timeout=4) as stream:
        geometry = json.loads(stream.readline())["geometry"]
        assert {g["type"] for g in geometry} >= {"box", "sphere"}, geometry
        first = json.loads(stream.readline())
        assert len(first["joints"]) == 14
        state = command("status")
        assert state["mode"] == "paused" and state["sandbox_available"]
        observed = []
        try:
            command("explore")
            next_poll = 0
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                pose = json.loads(stream.readline())
                if time.monotonic() < next_poll:
                    continue
                next_poll = time.monotonic() + 0.3
                state = command("status")
                if not observed or observed[-1] != state["reason"]:
                    observed.append(state["reason"])
                if state["mode"] == "paused":
                    break
            travel = math.dist(first["trunk"][:2], pose["trunk"][:2])
            assert travel > 0.12 and any("正在前进" in r for r in observed), (
                travel,
                observed,
            )
            assert any("前方有障碍" in r for r in observed), observed
            assert (
                state["mode"] == "paused"
                and abs(state["telemetry"]["applied"][0]) < 0.001
            ), state
            print(
                json.dumps(
                    dict(displacement_m=round(travel, 3), reasons=observed),
                    ensure_ascii=False,
                )
            )
        finally:
            command("pause")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "session_log", help="startup log of a fresh approach-wall session"
    )
    args = parser.parse_args()
    with open(args.session_log) as lines:
        exercise(next(line.strip() for line in lines if line.startswith("http://")))
