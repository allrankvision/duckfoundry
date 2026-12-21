"""Private socketpair only. Peer decodes each complete notification after stop."""

import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from m2_bounded_idle import BoundedIdle
from m2_host_timing import require
from verify_m2_bridge_delivery import command, load


def trial(codec, protocol, transport, case):
    with ThreadPoolExecutor(2) as pool:
        a, b = socket.socketpair()
        with a, b:
            link = transport.Transport(a)
            a.setblocking(False)
            signal = threading.Event()
            writer = BoundedIdle(link, protocol, signal)
            lock = link._send_lock
            blocked = case in ("cancel", "expired", "stalled")
            if blocked:
                lock.acquire()
            fill = 0
            if case in ("full", "resume", "no_read"):
                while True:
                    try:
                        fill += a.send(bytes(4096), socket.MSG_DONTWAIT)
                    except BlockingIOError:
                        break
            if case == "drop":
                b.close()
            start = time.monotonic_ns()
            f = pool.submit(writer.send, start)
            if case in ("cancel", "resume", "no_read"):
                time.sleep(0.01)
                require(
                    not f.done() and writer.ordinary == "started", "missing overlap"
                )

                def release():
                    require(signal.wait(1), "no stop")
                    time.sleep(0.01)
                    if case == "cancel":
                        lock.release()
                    if case == "resume":
                        b.settimeout(1)
                        require(
                            b.recv(fill, socket.MSG_WAITALL) == bytes(fill),
                            "bad pressure",
                        )

                helper = pool.submit(release)
            else:
                f.result(1)
                if case == "expired":
                    lock.release()
            stop = time.monotonic_ns()
            try:
                writer.stop()
            except TimeoutError:
                pass
            end = time.monotonic_ns()
            if case in ("cancel", "resume", "no_read"):
                helper.result(2)
            if case == "resume":
                fill = 0
            if case == "stalled":
                lock.release()
            ordinary = f.result(1)
            a.close()
            data = bytearray()
            if case != "drop":
                b.settimeout(1)
                while chunk := b.recv(65536):
                    data.extend(chunk)
            require(data[:fill] == bytes(fill), "fill mismatch")
            expected = {
                "normal": [1, 2],
                "drop": [],
                "cancel": [2],
                "expired": [2],
                "stalled": [],
                "full": [],
                "resume": [2],
                "no_read": [],
            }[case]
            payloads = [
                [2, "duck_command", [command(n, 10000 if n == 1 else 0)]]
                for n in expected
            ]
            raw = bytes(data[fill:])
            require(
                raw == b"".join(codec.packb(p, use_bin_type=True) for p in payloads),
                "wire mismatch",
            )
            reader = codec.Unpacker(raw=False)
            reader.feed(raw)
            require(
                list(reader) == payloads
                and writer.fence.done
                and writer.fence.failed == (2 not in expected),
                "receipt mismatch",
            )
            return {
                "case": case,
                "ordinary": ordinary,
                "terminal": writer.terminal,
                "peer": expected,
                "stop_ms": (end - stop) / 1e6,
                "total_ms": (end - start) / 1e6,
                "fill": fill,
                "hardware_clearance": False,
            }


if __name__ == "__main__":
    _, codec = load()
    from router_bridge import protocol, transport

    for case in (
        "normal",
        "cancel",
        "expired",
        "stalled",
        "full",
        "drop",
        "resume",
        "no_read",
    ) * 5:
        print(json.dumps(trial(codec, protocol, transport, case)), flush=True)
