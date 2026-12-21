"""Optional preflight and stopped-capture evidence for an already authorized local 0.5.0 Bridge.

Call outside the control loop, in the Router's Linux PID namespace. The
caller supplies a clean --app-pid-space observation and a matching live
inventory callback. This path is for the application, not a host observer. No
endpoint discovery, connect, retry, fallback or permission to operate.
"""

import socket
import struct
import sys
from copy import deepcopy
from threading import Lock
from types import SimpleNamespace

if __package__:
    from . import m2_router_archive as archive
    from . import m2_router_inventory as inventory
    from . import m2_router_timing as timing
else:
    import m2_router_archive as archive
    import m2_router_inventory as inventory
    import m2_router_timing as timing

require = timing.require


def _pid(sock):
    require(
        sys.platform == "linux" and sock.family == socket.AF_UNIX,
        "local Linux peer required",
    )
    cred = struct.Struct("=iII")
    return cred.unpack(
        sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, cred.size)
    )[0]


def _transport(bridge, pid):
    # Bridge 0.5.0 creates a new Transport for each connection. Hold a
    # reference, not a file descriptor number that may be reused on reconnect.
    connection = bridge._connection
    with connection._transport_lock:
        transport = connection._transport
        require(
            transport is not None and connection._is_connected_flag.is_set(),
            "Bridge disconnected",
        )
        require(_pid(transport._sock) == pid, "Router peer PID mismatch")
        return transport


def _start(bridge, observation, resample):
    """Replace timing.preflight once. Discard the result if the peer changed.

    A reconnect can redirect the read itself. This check only rejects its
    evidence. Never hold a Bridge lock across a call or disk observation.
    """
    require(
        observation.get("blockers") == []
        and observation.get("router_history_screen") == "runtime_header_required",
        "inventory not ready",
    )
    router = deepcopy(observation["router"])
    spaces = router.get("pid_spaces")
    require(
        inventory.shared_pid_space(spaces)
        and observation.get("app_router_pid_spaces") == spaces
        and observation.get("router_after") is None,
        "application PID namespace unverified",
    )
    screen = inventory.history_screen(
        router["running_file_matches"],
        router["explicit_options"],
        router["disk_strings"],
    )
    require(
        screen == router["history_screen"]
        and screen["status"] == "runtime_header_required",
        "inconsistent Router screen",
    )
    pid = int(router["unit"]["MainPID"])
    require(pid > 0 and resample() == router, "Router changed before query")
    original = _transport(bridge, pid)
    before = timing.preflight(bridge)
    require(resample() == router, "Router changed during query")
    require(_transport(bridge, pid) is original, "Bridge reconnected")
    rate = before["m2_pair_v1"]["rate"]
    require(rate in screen["fast_rates_within_limits"], "rate outside startup limits")
    return original, {
        "before": deepcopy(before),
        "router": router,
        "history_header_available": True,
        "history_retention_verified": False,
        "hardware_clearance": False,
    }


def probe(bridge, observation, resample):
    """Check only the header. No continuity claim beyond this call."""
    return _start(bridge, observation, resample)[1]


class HistorySession:
    """Keep one Bridge transport alive as an identity witness, never as a lock.

    Pass before to Trial and retain it separately for offline review. Call
    collect only after stopping. No polling during dispatch. The original
    capture survives failure, and no failed query can be retried here.
    """

    def __init__(self, bridge, observation, resample):
        self._original, self._receipt = _start(bridge, observation, resample)
        self._bridge = bridge
        self._resample = resample
        self._once = Lock()
        self._stage = "header"
        self._error = None

    @property
    def before(self):
        return deepcopy(self._receipt["before"])

    @property
    def evidence(self):
        return {
            **deepcopy(self._receipt),
            "stage": self._stage,
            "failure": self._error,
            "transport_checked_through_reply": self._stage == "published",
        }

    def _check(self):
        router = self._receipt["router"]
        require(self._resample() == router, "Router inventory changed")
        pid = int(router["unit"]["MainPID"])
        require(_transport(self._bridge, pid) is self._original, "Bridge reconnected")

    def _query(self, *args, **kwargs):
        require(self._stage == "stopped_capture", "duplicate history query")
        self._stage = "before_history"
        self._check()
        self._stage = "history_query"
        reply = self._bridge.call(*args, **kwargs)
        self._stage = "after_history"
        self._check()
        self._stage = "verify_archive"
        return reply

    def collect(self, path, sidecar, tag, boot, *, startup, preflight):
        require(self._once.acquire(blocking=False), "history session consumed")
        self._stage = "stopped_capture"
        try:
            require(
                type(preflight) is bytes and len(preflight) == 212,
                "missing MCU preflight",
            )
            digest = archive.collect(
                SimpleNamespace(call=self._query),
                path,
                sidecar,
                tag,
                boot,
                startup=startup,
                before=self.before,
                preflight=preflight,
            )
        except Exception as exc:
            self._error = type(exc).__name__
            raise
        self._stage = "published"
        return digest
