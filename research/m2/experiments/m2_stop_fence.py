"""One terminal handoff per controller lifetime (offline rt02 candidate)."""

import errno
import select
import socket
import sys
import threading
import time


class AdmissionClosed(ValueError):
    """The controller has stopped accepting ordinary sends."""


class StopFence:
    """Serialize shutdown with admissions, not with reply callbacks.

    A sender admitted before stop may still run. It must return before
    terminal delivery starts. A blocked transport can therefore still
    delay stop. Stop must run outside the sender and its callbacks.
    This host-side guard cannot confirm physical release.
    """

    def __init__(self, signal):
        self.signal = signal
        self.condition = threading.Condition()
        self.active = {}
        self.owner = None
        self.done = False
        self.failed = False
        self.terminal_write = "unknown"

        self._origin = None
        self._written = None

    @staticmethod
    def _native(bridge):
        module = type(bridge).__module__
        if module in ("router_bridge.bridge", "arduino.router_bridge.bridge"):
            package = module.rsplit(".", 1)[0]
            native = getattr(sys.modules.get(module), "Bridge", None)
            protocol = sys.modules.get(package + ".protocol")
            connection = getattr(bridge, "_connection", None)
            if (
                type(bridge) is native
                and protocol is not None
                and connection is not None
            ):
                return connection, protocol
        return None

    @staticmethod
    def _current(connection):
        with connection._transport_lock:
            return (
                connection._transport
                if connection._is_connected_flag.is_set()
                else None
            )

    def bind_terminal(self, bridge):
        """Pin the diagnostic session before dispatch, without granting a send."""
        native = self._native(bridge)
        if native is None:
            return
        with self.condition:
            if (
                self._origin is not None
                or self.active
                or self.owner is not None
                or self.signal.is_set()
            ):
                raise RuntimeError("late or duplicate terminal binding")
            link = self._current(native[0])
            if link is None:
                raise ConnectionError("no diagnostic transport")
            self._origin = link

    def terminal_current(self, bridge):
        """Live observation only. Check before and after reading the terminal page."""
        if not self.done or self.failed:
            return False
        native = self._native(bridge)
        if native is None:
            return self._origin is None and self.terminal_write == "unknown"
        return (
            self.terminal_write == "complete"
            and self._written is not None
            and self._written is self._origin
            and self._current(native[0]) is self._written
        )

    @staticmethod
    def _drop(connection, link):
        # A retired writer must not clear a replacement's connected flag.
        with connection._transport_lock:
            current = connection._transport is link
            if current:
                connection._is_connected_flag.clear()
                connection._transport = None
        if current:
            link.close()

    def _remaining(self, received):
        if self.signal.is_set():
            raise AdmissionClosed("controller stopped")
        age = time.monotonic_ns() - received
        if not 0 <= age < 75_000_000:
            raise TimeoutError("periodic feedback outside host window")
        return (75_000_000 - age) / 1e9

    def _periodic_write(self, controller, number, connection, link, data):
        received = round(controller.rx_time * 1e9)
        if self._current(connection) is not link:
            raise ConnectionError("periodic transport changed before lock")
        lock = link._send_lock
        while not lock.acquire(timeout=min(self._remaining(received), 0.002)):
            pass
        try:
            if self._current(connection) is not link:
                raise ConnectionError("periodic transport changed before write")
            # Per-call flag only. Never change the shared reader's socket mode.
            # One small DISARM envelope. Do not append another frame to a
            # truncated stream or queue residual bytes after expiry.
            # Darwin AF_UNIX can wait on a full buffer even with MSG_DONTWAIT.
            # Check readiness under the sole writer lock. This is a snapshot,
            # not a guarantee that the entire frame will fit.
            poll = select.poll()
            try:
                poll.register(link._sock, select.POLLOUT)
                events = poll.poll(0)
            except ValueError as exc:
                raise ConnectionError("invalid periodic socket") from exc
            if not events:
                raise BlockingIOError(errno.EAGAIN, "periodic socket not writable")
            if events[0][1] != select.POLLOUT:
                self._drop(connection, link)
                raise ConnectionError("periodic socket unavailable")
            self._remaining(received)
            previous = controller.seq
            controller.seq = number
            try:
                written = link._sock.send(data, socket.MSG_DONTWAIT)
            except BlockingIOError as exc:
                # A stream send returning EAGAIN queued nothing. We still
                # hold the controller lock, so the terminal can use this ID.
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    controller.seq = previous
                raise
            except OSError as exc:
                self._drop(connection, link)
                raise ConnectionError("periodic send failed") from exc
            if written != len(data):
                self._drop(connection, link)
                raise ConnectionError("incomplete periodic frame")
        finally:
            lock.release()
        if self._current(connection) is not link:
            raise ConnectionError("periodic transport changed during write")
        if time.monotonic_ns() - received >= 75_000_000:
            raise TimeoutError("periodic write returned late")

    def notify_periodic(self, controller, number, payload):
        """One admitted pulse under the controller lock, no cross-link retry.

        Refusal before I/O and EAGAIN consume no number. Preserve the
        reservation whenever any bytes could have become visible.
        """
        with self.condition:
            if threading.get_ident() not in self.active:
                raise RuntimeError("periodic send outside admission")
            link = self._origin
        if link is None:
            # Unbound applications and custom sinks retain original behavior.
            controller.seq = number
            controller.bridge.notify("duck_command", payload)
            return
        native = self._native(controller.bridge)
        if native is None:
            self.signal.set()
            raise ConnectionError("periodic bridge replaced")
        connection, protocol = native
        data = protocol.pack_notification("duck_command", (payload,))
        try:
            self._periodic_write(controller, number, connection, link, data)
        except OSError:
            self.signal.set()
            raise

    def notify_terminal(self, bridge, payload):
        """Once-only DISARM. A replacement link may receive the stop but
        cannot supply evidence for the old diagnostic. Never retry a write.
        """
        if threading.get_ident() != self.owner or self.done or self.active:
            raise RuntimeError("terminal outside shutdown")
        native = self._native(bridge)
        if native is None:
            bridge.notify("duck_command", payload)
            return
        connection, protocol = native
        data = protocol.pack_notification("duck_command", (payload,))
        link = self._current(connection)
        if link is None:
            self.terminal_write = "failed"
            raise ConnectionError("no terminal transport")
        try:
            link.send_all(data)
        except OSError as exc:
            self.terminal_write = "failed"
            self._drop(connection, link)
            raise ConnectionError("terminal send failed") from exc
        self._written = link
        if self._current(connection) is not link or (
            self._origin is not None and self._origin is not link
        ):
            self.terminal_write = "changed"
            raise ConnectionError("terminal transport changed")
        self.terminal_write = "complete"

    def send(self, notify, *args):
        caller = threading.get_ident()
        with self.condition:
            if self.signal.is_set() or self.owner is not None:
                raise AdmissionClosed("controller stopped")
            self.active[caller] = self.active.get(caller, 0) + 1
        try:
            return notify(*args)
        finally:
            with self.condition:
                self.active[caller] -= 1
                if not self.active[caller]:
                    del self.active[caller]
                if not self.active:
                    self.condition.notify_all()

    def stop(self, terminal):
        caller = threading.get_ident()
        with self.condition:
            self.signal.set()
            if caller in self.active or (caller == self.owner and not self.done):
                raise RuntimeError("reentrant stop during notification")
            if self.owner is not None:
                self.condition.wait_for(lambda: self.done)
                if self.failed:
                    raise RuntimeError("previous terminal handoff failed")
                return
            self.owner = caller

        success = False
        try:
            with self.condition:
                self.condition.wait_for(lambda: not self.active)
            terminal()
            success = True
        finally:
            with self.condition:
                self.failed = not success
                self.done = True
                self.condition.notify_all()
