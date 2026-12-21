"""Only the pinned offline rt02 stop candidate, disposable Unix peers and DISARM."""

import argparse
import json
import socket
import tempfile
from contextlib import ExitStack

import m2_shadow_load as shadow
from m2_host_timing import require
from m2_socket_trace import Writes
from verify_m2_stream import ARCHIVE, libraries

CASES = ("offline", "closed", "partial", "unread", "decoded")


def trial(lib, Bridge, case):
    import wire
    from pip._vendor import msgpack
    from router_bridge import protocol

    class Prefix(Writes):
        def send(self, view):
            if case == "partial" and not self.rows:
                written = super().send(view[:8])
                self.sock.shutdown(socket.SHUT_WR)
                self.interrupted = True
                return written
            return super().send(view)

    with ExitStack() as stack:
        path = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")) + "/peer"
        listener = stack.enter_context(
            socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        )
        listener.bind(path)
        listener.listen(1)
        listener.settimeout(2)
        bridge = Bridge("unix://" + path)
        stack.callback(bridge.disconnect)
        require(bridge.connect(timeout=2), "no local connection")
        peer = stack.enter_context(listener.accept()[0])
        listener.close()
        peer.settimeout(2)
        transport = bridge._connection._transport
        writes = Prefix(transport._sock)
        writes.interrupted = False
        transport._sock = writes
        controller = lib.posture.PostureController(bridge, data_dir=lib.folder)
        controller.mode = "shadow"
        expected = protocol.pack_notification(
            "duck_command",
            (wire.encode_command(1, 0, 0, controller.policy.default_deg),),
        )
        if case == "offline":
            bridge.disconnect()
        elif case == "closed":
            peer.close()

        def attempt():
            try:
                controller.stop()
            except (ConnectionError, RuntimeError) as exc:
                return type(exc).__name__
            return "returned"

        first = attempt()
        second = attempt()
        fence = controller._m2_fence
        require(
            fence.done
            and not fence.active
            and controller.seq == 1
            and controller.mode == "off",
            "stop state",
        )
        data = b"".join(bytes.fromhex(row[3]) for row in writes.rows)
        length = {"closed": 0, "offline": 0, "partial": 8}.get(case, len(expected))
        require(writes.interrupted == (case == "partial"), "missing half-close")
        require(data == expected[:length], "unexpected local bytes")
        if case == "unread":
            peer.close()
        bridge.disconnect()
        received = None
        if case not in ("unread", "closed"):
            received = b""
            while chunk := peer.recv(4096):
                received += chunk
            require(data == received, "different peer bytes")
        if case == "decoded":
            packet = msgpack.unpackb(received, raw=False)
            require(
                packet[:2] == [2, "duck_command"] and len(packet[2]) == 1,
                "wrong notification",
            )
            fields = wire.COMMAND.unpack(packet[2][0])
            require(fields[:7] == (b"DQC1", 1, 0, 0, 0, 0, 0), "wrong terminal")
        return {
            "case": case,
            "first": first,
            "second": second,
            "failed": fence.failed,
            "terminal_write": getattr(fence, "terminal_write", "unknown"),
            "local_bytes": len(data),
            "expected": len(expected),
            "peer_bytes": None if received is None else len(received),
            "peer_complete": received == expected if received is not None else None,
            "physical_release_verified": False,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument(
        "--legacy", action="store_true", help="expect the pre-fix candidate"
    )
    args = parser.parse_args()
    require(args.repeat > 0, "empty run")
    bridge_class, _ = libraries()
    with ExitStack() as stack:
        lib = shadow.runtime(stack, ARCHIVE, stop_fence=True)
        for _ in range(args.repeat):
            for name in CASES:
                row = trial(lib, bridge_class, name)
                print(json.dumps(row), flush=True)
                failed = not args.legacy and name in ("offline", "closed", "partial")
                status = (
                    "unknown" if args.legacy else ("failed" if failed else "complete")
                )
                require(
                    row["failed"] is failed
                    and row["terminal_write"] == status
                    and row["first"] == ("ConnectionError" if failed else "returned")
                    and row["second"] == ("RuntimeError" if failed else "returned"),
                    "stop error did not reach caller",
                )
