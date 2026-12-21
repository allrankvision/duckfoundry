import struct
import tempfile
import threading
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

import m2_router_session as session
from test_m2_router_timing import sample, sparse


class Session(unittest.TestCase):
    def setUp(self):
        inv = session.inventory
        args = {"--serial-port": "/dev/ttyHS1", "--serial-max-baudrate": "1000000"}
        markers = dict.fromkeys(inv.HISTORY_MARKERS, True)
        self.router = {
            "pid_spaces": {
                "status": "same",
                "observer_matches_app": True,
                "observer_matches_router": True,
                "instance_sha256": "a" * 64,
            },
            "unit": {"MainPID": "22", "InvocationID": "a" * 32},
            "running_file_matches": True,
            "explicit_options": args,
            "disk_strings": markers,
            "history_screen": inv.history_screen(True, args, markers),
        }
        self.report = {
            "router": self.router,
            "app_router_pid_spaces": deepcopy(self.router["pid_spaces"]),
            "blockers": [],
            "router_history_screen": "runtime_header_required",
        }
        self.bridge = Mock()
        self.conn = self.bridge._connection
        self.conn._transport_lock = threading.Lock()
        self.conn._is_connected_flag.is_set.return_value = True
        self.bridge.call.return_value = sample(10) | {"m2_ack_v2": sparse(10, [])}
        self.pid = self.enterContext(patch.object(session, "_pid", return_value=22))

    def probe(self):
        return session.probe(self.bridge, self.report, lambda: deepcopy(self.router))

    def test_success(self):
        result = self.probe()
        self.bridge.call.assert_called_once()
        self.assertEqual(session.timing.check_preflight(result["before"]), (10, 10))
        self.assertFalse(
            result["hardware_clearance"] or result["history_retention_verified"]
        )

    def test_application_identity_before_any_query(self):
        spaces = self.router["pid_spaces"]
        for change in (
            None, {}, spaces | {"status": "different"}, spaces | {"status": "unknown"},
            spaces | {"observer_matches_app": 1}, spaces | {"observer_matches_router": False},
            spaces | {"instance_sha256": "a"}, spaces | {"instance_sha256": "b" * 64},
        ):
            with self.subTest(change=change):
                report = deepcopy(self.report)
                if change is None:
                    del report["router"]["pid_spaces"]
                    del report["app_router_pid_spaces"]
                else:
                    report["router"]["pid_spaces"] = change
                    if change.get("instance_sha256") != "b" * 64:
                        report["app_router_pid_spaces"] = change
                sample_router = Mock()
                with self.assertRaisesRegex(ValueError, "PID namespace"):
                    session.HistorySession(self.bridge, report, sample_router)
                sample_router.assert_not_called()
                self.pid.assert_not_called()
                self.bridge.call.assert_not_called()

    def test_no_call(self):
        for case in ("stock", "markers", "peer", "offline", "changed"):
            with self.subTest(case=case):
                report = deepcopy(self.report)
                if case == "stock":
                    report["blockers"] = ["stock"]
                if case == "markers":
                    report["router"]["disk_strings"]["m2_ack_v2"] = False
                self.pid.return_value = 23 if case == "peer" else 22
                self.conn._is_connected_flag.is_set.return_value = case != "offline"
                with self.assertRaises(ValueError):
                    session.probe(
                        self.bridge,
                        report,
                        lambda case=case: {} if case == "changed" else self.router,
                    )
                self.bridge.call.assert_not_called()

    def test_discard_once(self):
        for case in ("transport", "restart", "peer", "rate", "missing"):
            with self.subTest(case=case):
                self.bridge.call.reset_mock()
                self.pid.return_value = 22

                def reply(*args, case=case, **kwargs):
                    if case == "transport":
                        self.conn._transport = Mock()
                    if case == "restart":
                        self.router["unit"]["InvocationID"] = "b" * 32
                    if case == "peer":
                        self.pid.return_value = 23
                    if case == "missing":
                        return sample(10)
                    if case == "rate":
                        return sample(10, 2000000) | {
                            "m2_ack_v2": session.timing.HEADER.pack(
                                b"M2A2", 7, 8, 2000000, 10, 10, b"A" * 26
                            )
                        }
                    return self.bridge.call.return_value

                self.bridge.call.side_effect = reply
                with self.assertRaises(ValueError):
                    self.probe()
                self.bridge.call.assert_called_once()

    def test_session(self):
        for case in ("ok", "between", "during", "timeout", "inventory", "preflight"):
            with self.subTest(case=case):
                self.bridge.call.reset_mock()
                self.bridge.call.side_effect = None
                session_guard = session.HistorySession(
                    self.bridge, self.report, lambda: deepcopy(self.router)
                )
                changed = session_guard.before
                changed["current"]["rx_data_frames"] = 55
                self.assertEqual(session_guard.before["current"]["rx_data_frames"], 10)
                if case == "between":
                    self.conn._transport = Mock()
                if case == "inventory":
                    self.router["unit"]["MainPID"] = "23"

                def response(*args, case=case, **kwargs):
                    if case == "during":
                        self.conn._transport = Mock()
                    if case == "timeout":
                        raise TimeoutError
                    return sample(20) | {"m2_ack_v2": sparse(20, [])}

                self.bridge.call.side_effect = response
                kw = {
                    "startup": bytes(range(16)),
                    "preflight": None if case == "preflight" else bytes(212),
                }
                with (
                    patch.object(
                        session.archive, "_check", return_value={"segments": []}
                    ),
                    patch.object(session.archive, "review"),
                    tempfile.TemporaryDirectory() as tmp,
                ):
                    path = Path(tmp) / "capture"
                    path.write_bytes(b"stopped")
                    args = (path, path.with_suffix(".router"), "tag", "boot")
                    if case == "ok":
                        session_guard.collect(*args, **kw)
                    else:
                        with self.assertRaises((ValueError, TimeoutError)):
                            session_guard.collect(*args, **kw)
                    self.assertEqual(args[1].exists(), case == "ok")
                    self.assertEqual(path.read_bytes(), b"stopped")
                    prior = session_guard.evidence
                    with self.assertRaisesRegex(ValueError, "consumed"):
                        session_guard.collect(*args, **kw)
                    self.assertEqual(prior, session_guard.evidence)
                    self.assertEqual(
                        prior["transport_checked_through_reply"], case == "ok"
                    )
                    self.assertEqual(prior["failure"] is None, case == "ok")
                    self.assertEqual(
                        self.bridge.call.call_count,
                        1 if case in ("between", "inventory", "preflight") else 2,
                    )
                self.router["unit"]["MainPID"] = "22"


class Peer(unittest.TestCase):
    def test_linux_cred(self):
        sock = Mock(family=session.socket.AF_UNIX)
        sock.getsockopt.return_value = struct.pack("=iII", 22, 300, 400)
        with (
            patch.object(session.sys, "platform", "linux"),
            patch.object(session.socket, "SO_PEERCRED", 17, create=True),
        ):
            self.assertEqual(session._pid(sock), 22)
            sock.getsockopt.assert_called_once_with(session.socket.SOL_SOCKET, 17, 12)
