"""Offline rt02 service lifetime. A returned send is not a delivery receipt."""

import builtins
import gc
import logging
import queue
import signal
import sys
import threading
from logging.handlers import RotatingFileHandler


class ObservedFile(RotatingFileHandler):
    """The logging module normally handles emit errors without raising."""

    emit_failures = 0

    def handleError(self, record):
        self.emit_failures += 1
        super().handleError(record)


class LogDrain:
    """Stop accepting records before the marker. Only the owner calls close."""

    def __init__(self, events):
        self.events = events
        self.gate = threading.Lock()
        self.closed = False
        self.marked = False
        self.late = 0
        self.drained = threading.Event()

    def submit(self, row):
        with self.gate:
            if self.closed:
                self.late += 1
                return False
            self.events.put_nowait(row)  # retain the existing queue.Full counter
            return True

    def _mark_locked(self):
        if self.closed and not self.marked:
            try:
                self.events.put_nowait(None)
            except queue.Full:
                # The single consumer retries after its next get(), even
                # if the owner already timed out and will never retry.
                return
            self.marked = True

    def take(self):
        row = self.events.get()
        with self.gate:
            self._mark_locked()
        return row

    def close(self, writer, timeout=2):
        with self.gate:
            self.closed = True
            self._mark_locked()
        # Do not hold the admission lock while waiting for I/O.
        writer.join(timeout=timeout)
        if writer.is_alive():
            raise TimeoutError("servo log writer still alive")
        if not self.drained.is_set():
            raise RuntimeError("servo log writer exited before closing the file")


def join(thread):
    thread.join(timeout=2)
    if thread.is_alive():
        raise TimeoutError("controller thread still alive")


class LifecycleLog(logging.Handler):
    """Observe the framework's actual Logger instances, never the root logger."""

    def __init__(self, app_module, peripheral_module):
        super().__init__(logging.WARNING)
        self.modules = (app_module, peripheral_module)
        self.sources = tuple(m.logger for m in self.modules)
        self.problem = None

    @classmethod
    def for_app(cls, app, peripherals):
        return cls(
            sys.modules[type(app).__module__], sys.modules[type(peripherals).__module__]
        )

    def attach(self):
        if self.sources[0] is self.sources[1] or not all(
            isinstance(x, logging.Logger) for x in self.sources
        ):
            raise RuntimeError("missing lifecycle loggers")
        for logger in self.sources:
            logger.addHandler(self)
        self.check()

    def emit(self, record):
        # No file or network operations and no arbitrary record formatting.
        if self.problem is None:
            self.problem = (
                record.exc_info[1]
                if record.exc_info and record.exc_info[1]
                else RuntimeError(str(record.msg))
            )

    def check(self):
        for module, logger in zip(self.modules, self.sources, strict=True):
            if (
                module.logger is not logger
                or self not in logger.handlers
                or logger.filters
                or self.filters
                or self.level > logging.WARNING
                # Standalone Arduino loggers aren't in the manager's registry.
                # isEnabledFor can retain a cached result after setLevel().
                or logger.getEffectiveLevel() > logging.WARNING
                or logger.manager.disable >= logging.WARNING
                or not logger.isEnabledFor(logging.WARNING)
            ):
                raise RuntimeError("lifecycle warnings unavailable")
        with self.lock:
            problem = self.problem
            self.problem = None
        if problem is not None:
            raise problem

    def close(self):
        for logger in self.sources:
            if isinstance(logger, logging.Logger):
                logger.removeHandler(self)
        super().close()


def run(*args, trial=None, **kwargs):
    if trial is None:
        return _run(*args, **kwargs)
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("diagnostic owner must run on main thread")
    previous = {}
    try:
        for signum in (signal.SIGTERM, signal.SIGINT):
            previous[signum] = signal.signal(signum, trial.cancel)
        return _run(*args, trial=trial, **kwargs)
    finally:
        if trial.watch is not None:
            trial.watch.close()
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _run(
    controller,
    clock,
    worker,
    bridge,
    bridge_recovery,
    avoidance,
    tof,
    ipc,
    mouth_receiver,
    access,
    voice,
    app,
    *,
    trial=None,
):
    """Keep the original start order. Never wait for service close before stop.

    No time bound on transport or arbitrary Python calls is assumed. This
    runs on the owner thread, outside all sender locks and callbacks.
    """
    active = set()
    failures = []

    def attempt(label, fn):
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised after cleanup.
            if hasattr(exc, "add_note"):
                exc.add_note(label)
            failures.append(exc)

    def start(label, service):
        service.start()
        active.add(label)
        if trial is not None:
            trial.check_signal()

    def body():
        if trial is not None:
            if trial.watch is None:
                trial.watch = LifecycleLog.for_app(app, trial.peripherals)
            trial.watch.attach()
        start("clock", clock)
        start("bridge_recovery", bridge_recovery)
        start("avoidance", avoidance)
        start("worker", worker)
        start("ipc", ipc)
        start("mouth_receiver", mouth_receiver)
        start("access", access)
        start("voice", voice)
        if trial is None:
            app.run()
            return
        # App.run may terminate the interpreter rather than return to finally.
        # Keep this owner on the main thread through the publication decision.
        trial.peripherals.reset()
        active.add("app")
        app.start_bricks()
        trial.watch.check()
        trial.check_app(stopped=False)
        trial.check_signal()
        trial.start(controller, worker, clock)
        while trial.thread.is_alive() and not controller.stop_event.is_set():
            trial.thread.join(0.01)
            trial.watch.check()
            trial.check_signal()

    try:
        attempt("startup or App.run", body)
    finally:
        # Even a stalled recovery shutdown must not admit another dispatch.
        attempt("cancel dispatch", controller.stop_event.set)
        # Only request recovery cancellation here. Its close() joins a
        # potentially blocked thread. Keep the bridge open for DISARM.
        attempt("cancel recovery", lambda: bridge_recovery.stop.set())
        attempt("controller.stop", controller.stop)
        if trial is not None:
            attempt("join readout", trial.finish)
            failures.extend(trial.errors)
        if "app" in active:
            attempt("stop app", app.stop_bricks)
            attempt("release peripherals", trial.release)
            attempt("verify app shutdown", lambda: trial.check_app(stopped=True))
            attempt("verify lifecycle logs", trial.watch.check)
        if "worker" in active or worker.ident is not None:
            attempt("join policy", lambda: join(worker))
        if (
            "clock" in active
            or getattr(getattr(clock, "thread", None), "ident", None) is not None
        ):
            attempt("join idle", lambda: join(clock.thread))
        for label, service in (
            ("bridge_recovery", bridge_recovery),
            ("avoidance", avoidance),
            ("tof", tof),
            ("mouth_receiver", mouth_receiver),
            ("access", access),
            ("voice", voice),
            ("ipc", ipc),
        ):
            # shutdown() before serve_forever() can block forever.
            # Do not unlink a path for a receiver that never started.
            if (
                label == "tof"
                or (
                    label == "mouth_receiver"
                    and getattr(service, "socket", None) is not None
                )
                or label in active
                or getattr(getattr(service, "thread", None), "ident", None) is not None
            ):
                attempt(label + ".close", service.close)
                for attr in ("thread", "speech_thread", "_thread"):
                    thread = getattr(service, attr, None)
                    if thread is not None and thread.is_alive():
                        failures.append(TimeoutError(f"{label}.{attr} still alive"))
            elif label == "ipc":
                attempt("unstarted ipc", lambda: ipc.server.server_close())
        attempt("bridge.disconnect", bridge.disconnect)
        attempt("log.close", controller.servo_feedback_log.close)
        tape = getattr(clock, "tape", None)
        if tape is not None:
            if tape.collection_event in gc.callbacks:
                attempt(
                    "detach recorder",
                    lambda: gc.callbacks.remove(tape.collection_event),
                )
            if tape.error:
                failures.append(RuntimeError("timing recorder error"))
    if len(failures) == 1:
        raise failures[0]
    if failures:
        group = getattr(builtins, "BaseExceptionGroup", None)
        if group is not None:
            raise group("rt02 application and shutdown errors", failures)
        # Preserve all causes on older Python runtimes.
        failures[0].shutdown_errors = tuple(failures[1:])
        raise failures[0]
    if trial is not None:
        trial.check_signal()
        return trial.capture.export_stopped(
            trial.output, check_publish=trial.check_publish
        )


class Trial:
    """One diagnostic window. The owner supplies a tested App exit adapter."""

    def __init__(
        self,
        path,
        output,
        boot_id,
        request_exit,
        *,
        peripherals,
        check_app,
        segment_links=None,
        with_stages=False,
        expected_startup=None,
        preflight=None,
        router_before=None,
    ):
        if not callable(request_exit) or not callable(boot_id):
            raise TypeError("missing exit or boot adapter")
        if not callable(check_app):
            raise TypeError("missing app observer")
        if (with_stages in ("query", "rx", "budget", "first", "slot")) != (preflight is not None):
            raise ValueError("preflight mode")
        self.preflight = preflight
        if (with_stages in ("link", "query", "rx", "budget", "first", "slot") or expected_startup is not None) and (
            segment_links is None
            or type(expected_startup) is not bytes
            or len(expected_startup) != 16
            or not any(expected_startup)
        ):
            raise ValueError("missing external MCU startup")
        if with_stages in ("query", "rx", "budget", "first", "slot"):
            import m2_router_timing as timing
            import m2_readout

            startup_reader = m2_readout.startup_query(with_stages)

            timing.check_preflight(router_before)
            (_, _, _, ids), _ = timing.pair.snapshot(router_before)
            if ids != tuple(segment_links):
                raise ValueError("different Router link pair")
            if startup_reader.identify(preflight) != expected_startup:
                raise ValueError("different preflight startup")
            segment_links = ids
        elif router_before is not None:
            raise ValueError("unexpected Router preflight")
        self.expected_startup = expected_startup
        self.with_stages = with_stages
        self.segment_links = segment_links
        self.peripherals = peripherals
        self.check_app = check_app
        self.watch = None
        self.path = path
        self.output = output
        self.boot_id = boot_id
        self.request_exit = request_exit
        self.thread = None
        self.capture = None
        self.errors = []
        self.interrupted = None

    def cancel(self, signum, frame):
        # A signal may interrupt a lock acquisition. Only latch it here.
        self.interrupted = signum

    def check_publish(self):
        self.check_signal()
        self.watch.check()

    def check_signal(self):
        if self.interrupted is not None:
            raise InterruptedError(f"signal {self.interrupted}")

    @staticmethod
    def _wait(controller, worker, clock, capture=None):
        import time
        if __package__:
            from .m2_host_timing import FINISH_SEQ, ReadoutSignal
        else:
            from m2_host_timing import FINISH_SEQ, ReadoutSignal

        end = time.monotonic() + (25 if capture is None else 1900)
        signal = controller.stop_event
        notified = False
        while not controller.stop_event.is_set():
            if time.monotonic() >= end:
                raise TimeoutError("feedback window expired")
            if clock.error or not worker.is_alive() or not clock.thread.is_alive():
                raise RuntimeError("worker unavailable")
            if not controller.lock.acquire(timeout=0.075):
                raise TimeoutError("controller busy")
            try:
                if controller.stop_event is not signal or signal.is_set():
                    raise RuntimeError("stopped during capture")
                fb = controller.feedback
                if getattr(controller, "bridge_recovery", None):
                    raise RuntimeError("recovery during diagnostic")
                if (
                    controller.mode != "shadow"
                    or controller.arm_pending
                    or controller.last_error
                ):
                    raise RuntimeError("not in idle shadow")
                if capture is not None:
                    capture.check_epoch(controller)
                if fb is not None:
                    if (
                        fb.enabled
                        or not 0 <= time.monotonic() - controller.rx_time < 0.075
                    ):
                        raise RuntimeError("enabled or stale feedback")
                    if capture is None or fb.seq >= FINISH_SEQ:
                        return
                if notified:
                    raise RuntimeError("finish feedback regressed")
            finally:
                controller.lock.release()
            if capture is not None and isinstance(signal, ReadoutSignal):
                # A hint, not permission to read. Recheck the controller,
                # epoch, worker and freshness under the existing lock.
                notified = signal.wait_readout(0.05)
            else:
                controller.stop_event.wait(0.01 if capture is None else 0.05)
        raise RuntimeError("stopped during capture")

    def _execute(self, controller, worker, clock):
        try:
            import time

            from m2_capture_reader import Capture

            self._wait(controller, worker, clock)
            with Capture(
                controller,
                time.monotonic,
                self.boot_id,
                readout_path=self.path,
                with_incident=True,
                with_voltage=True,
                with_timing=True,
                segment_links=self.segment_links,
                with_stages=self.with_stages,
                preflight=self.preflight,
            ) as cap:
                self.capture = cap
                if (
                    self.expected_startup is not None
                    and cap.startup != self.expected_startup
                ):
                    raise ValueError("MCU startup changed before dispatch")
                cap.attach_before_dispatch()
                self._wait(controller, worker, clock, cap)
                clock.tape.stop(controller)
                if self.segment_links is None:
                    cap.collect(paged=True)
                else:
                    cap.collect_and_stop(observe_terminal=True)
        except BaseException as error:  # noqa: BLE001 - transferred to owner for re-raise
            self.errors.append(error)
        finally:
            for fn in (controller.stop, self.request_exit):
                try:
                    fn()
                except BaseException as error:  # noqa: BLE001 - transferred to owner for re-raise
                    self.errors.append(error)

    def start(self, controller, worker, clock):
        if self.thread is not None:
            raise RuntimeError("spent trial")
        self.thread = threading.Thread(
            target=self._execute,
            args=(controller, worker, clock),
            name="m2-readout",
            daemon=True,
        )
        self.thread.start()

    def release(self):
        if self.peripherals.stop_all_once():
            raise TimeoutError("peripheral release incomplete")

    def finish(self):
        if self.thread is not None and self.thread.ident is not None:
            join(self.thread)
