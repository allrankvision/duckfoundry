"""Local-only Bridge 0.5.0 return vs peer evidence. No board or app."""

import hashlib
import json
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

from m2_host_timing import require
from m2_shadow_load import COMMAND
from m2_stop_fence import StopFence

WHEEL = (
    Path(__file__).resolve().parents[1]
    / "runs/m2-goal-p0batchclient-20261220/arduino_router_bridge-0.5.0-py3-none-any.whl"
)
PIN = "b7d280d239d471d7b28d5690467129dd0bc0b74177b25c505d565b8c980c991b"
clock = time.monotonic_ns


def load():
    from pip._vendor import msgpack

    require(
        hashlib.sha256(WHEEL.read_bytes()).hexdigest() == PIN, "bridge wheel changed"
    )
    sys.path.insert(0, str(WHEEL) + "/arduino")
    sys.modules["msgpack"] = msgpack
    from router_bridge import Bridge

    with ZipFile(WHEEL) as archive:
        for name in ("bridge", "transport", "connection", "protocol"):
            member = "arduino/router_bridge/" + name + ".py"
            module = sys.modules["router_bridge." + name]
            require(module.__file__ == str(WHEEL / member), "unbound module")
            require(archive.read(member), "missing source")
    return Bridge, msgpack


def command(number, source):
    return COMMAND.pack(b"DQC1", number, source, 0, 0, 0, 0, *([0.0] * 15))


def trial(bridge_class, codec, case):
    signal = threading.Event()
    fence = StopFence(signal)
    admitted = threading.Event()
    stamps = {}
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as folder,
        socket.socket(socket.AF_UNIX) as listener,
        ThreadPoolExecutor(3) as pool,
    ):
        path = str(Path(folder) / "peer")
        listener.bind(path)
        listener.listen(1)
        listener.settimeout(2)
        bridge = bridge_class("unix://" + path)

        def send():
            stamps["send"] = clock()
            admitted.set()
            require(
                bridge.notify("duck_command", command(1, 10000)) is None,
                "unexpected result",
            )
            stamps["returned"] = clock()

        def terminal():
            stamps["terminal"] = clock()
            require(
                bridge.notify("duck_command", command(2, 0)) is None,
                "unexpected terminal",
            )
            stamps["done"] = clock()

        try:
            if case == "offline":
                fence.send(send)
                fence.stop(terminal)
                return {
                    "case": case,
                    "returned": fence.done and not fence.failed,
                    "commands": [],
                }
            require(bridge.connect(timeout=2), "no connection")
            with listener.accept()[0] as peer:
                listener.close()
                peer.settimeout(2)
                reader = codec.Unpacker(raw=False)
                pressure = pool.submit(bridge.notify, "local_fill", bytes(900000))
                first = peer.recv(1)
                require(first and not pressure.done(), "no pressure")
                reader.feed(first)
                normal = pool.submit(fence.send, send)
                require(admitted.wait(1), "admission timeout")
                stop = pool.submit(fence.stop, terminal)
                require(signal.wait(1), "signal timeout")
                time.sleep(0.10)
                require(
                    not pressure.done()
                    and not normal.done()
                    and not stop.done()
                    and "terminal" not in stamps,
                    "expected blocked stop",
                )
                stamps["release"] = clock()
                if case == "disconnect":
                    bridge.disconnect()
                commands = []
                while len(commands) < 2:
                    data = peer.recv(65536)
                    if not data:
                        break
                    reader.feed(data)
                    for message in reader:
                        if message[1] == "local_fill":
                            require(
                                message == [2, "local_fill", [bytes(900000)]],
                                "fill malformed",
                            )
                        else:
                            index = len(commands) + 1
                            require(
                                message
                                == [
                                    2,
                                    "duck_command",
                                    [command(index, 10000 if index == 1 else 0)],
                                ],
                                "unexpected packet",
                            )
                            commands.append(index)
                for job in (pressure, normal, stop):
                    job.result(2)
                require(
                    fence.done
                    and not fence.failed
                    and stamps["release"]
                    <= stamps["returned"]
                    <= stamps["terminal"]
                    <= stamps["done"],
                    "bad stop order",
                )
                require(
                    commands == ([1, 2] if case == "drain" else []),
                    "unexpected delivery",
                )
                return {
                    "case": case,
                    "returned": True,
                    "commands": commands,
                    "ns": stamps,
                }
        finally:
            bridge.disconnect()


if __name__ == "__main__":
    bridge_class, codec = load()
    for case in ("offline", "drain", "disconnect") * 3:
        print(json.dumps(trial(bridge_class, codec, case)), flush=True)
