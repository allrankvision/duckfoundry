"""Offline terminal send vs actual automatic reconnect. Private Unix peers only."""

import argparse
import json
import socket
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import m2_shadow_load as shadow
from m2_host_timing import require
from m2_link_generation import capture
from verify_m2_stream import ARCHIVE, libraries


def trial(lib, Bridge, case, legacy):
    import wire
    from router_bridge import protocol

    with ExitStack() as stack:
        directory = stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp"))
        path = directory + "/peer"
        listener = stack.enter_context(socket.socket(socket.AF_UNIX))
        listener.bind(path)
        listener.listen(2)
        listener.settimeout(7)
        pool = stack.enter_context(ThreadPoolExecutor(1))
        bridge = Bridge("unix://" + path)
        stack.callback(bridge.disconnect)
        require(bridge.connect(timeout=2), "initial connect")
        old = stack.enter_context(listener.accept()[0])
        old.settimeout(2)
        conn = bridge._connection
        first = capture(conn)
        c = lib.posture.PostureController(bridge, data_dir=lib.folder)
        c.mode = "shadow"
        fence = c._m2_fence
        if not legacy:
            fence.bind_terminal(bridge)
        expected = protocol.pack_notification(
            "duck_command", (wire.encode_command(1, 0, 0, c.policy.default_deg),)
        )
        entered = threading.Event()
        release = threading.Event()
        stack.callback(release.set)
        original = first.send_all

        def delayed(data):
            require(data == expected, "unexpected notification")
            if case == "late_success":
                original(data)
            entered.set()
            require(release.wait(9), "stalled reconnect")
            if case == "late_error":
                original(data)

        def stop():
            try:
                c.stop()
            except ConnectionError:
                return "failed"
            return "returned"

        if case in ("late_error", "late_success"):
            first.send_all = delayed
            task = pool.submit(stop)
            require(entered.wait(2), "send not reached")
        elif case == "after_return":
            require(stop() == "returned", "terminal failed")
        sent_old = case in ("late_success", "after_return")
        if sent_old:
            require(old.recv(len(expected), socket.MSG_WAITALL) == expected, "old peer")
        old.close()
        new = stack.enter_context(listener.accept()[0])
        listener.close()
        new.settimeout(2)
        require(conn.wait_connected(2), "not connected")
        second = capture(conn)
        require(second is not None and first is not second, "same connection")
        release.set()
        if case == "before_stop":
            outcome = stop()
        elif case == "after_return":
            outcome = "returned"
        else:
            outcome = task.result(2)
        live = conn.wait_connected(0)
        try:
            c.stop()
            repeated = "returned"
        except RuntimeError:
            repeated = "failed"
        valid = not fence.failed if legacy else fence.terminal_current(bridge)
        # A second, distinct controller submits a different sequence. An
        # online flag alone cannot demonstrate that the new peer can read.
        fresh = lib.posture.PostureController(bridge, data_dir=lib.folder)
        fresh.mode = "shadow"
        fresh.seq = 10
        extra = protocol.pack_notification(
            "duck_command", (wire.encode_command(11, 0, 0, fresh.policy.default_deg),)
        )
        if not legacy:
            fresh._m2_fence.bind_terminal(bridge)
        try:
            fresh.stop()
        except ConnectionError:
            require(legacy and case == "late_error", "new controller failed")
        if not legacy:
            require(fresh._m2_fence.terminal_current(bridge), "fresh stop not bound")
        bridge.disconnect()
        data = b""
        while buf := new.recv(4096):
            data += buf
        require(
            data
            == (expected if case == "before_stop" else b"") + (extra if live else b""),
            "new peer traffic",
        )
        require(
            live == (not legacy or case != "late_error"), "unexpected new link state"
        )
        failed = case == "late_error" or (not legacy and case != "after_return")
        require(
            fence.done
            and fence.failed == failed
            and c.seq == 1
            and outcome == repeated == ("failed" if failed else "returned"),
            "stop outcome",
        )
        require(valid == (legacy and not failed), "receipt scope")
        return {
            "case": case,
            "legacy": legacy,
            "new_connected": live,
            "old_received": sent_old,
            "new_received": data.startswith(expected),
            "fresh_received": data.endswith(extra),
            "outcome": outcome,
            "write": fence.terminal_write,
            "eligible": valid,
            "hardware_clearance": False,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    Bridge, _ = libraries()
    with ExitStack() as stack:
        lib = shadow.runtime(stack, ARCHIVE, stop_fence=True)
        for case in ("late_error", "late_success", "before_stop", "after_return"):
            print(json.dumps(trial(lib, Bridge, case, args.legacy)), flush=True)
