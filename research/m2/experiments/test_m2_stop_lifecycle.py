"""Memory-only tests of the app owner's startup and shutdown order."""

import logging
import queue
import threading
import unittest
from types import SimpleNamespace as NS

if __package__:
    from . import m2_stop_lifecycle as service
else:
    import m2_stop_lifecycle as service


START = [
    "clock",
    "bridge_recovery",
    "avoidance",
    "worker",
    "ipc",
    "mouth_receiver",
    "access",
    "voice",
]
CLOSE = [
    "bridge_recovery",
    "avoidance",
    "tof",
    "mouth_receiver",
    "access",
    "voice",
    "ipc",
]


class Owner(unittest.TestCase):
    def test_query_before_launch(self):
        import m2_router_timing as timing
        import m2_startup_reader as reader
        from test_m2_router_pair import sample
        from test_m2_router_timing import sparse

        request = b"M2Q1" + bytes(range(16))
        startup = bytes(range(1, 17))
        opts = {
            "segment_links": (7, 8),
            "expected_startup": startup,
            "preflight": request * 2 + reader.STAMP + startup + bytes(92),
            "router_before": sample(10) | {timing.PREFLIGHT: sparse(10, []).hex()},
        }

        def trial(**changes):
            return service.Trial(
                None,
                None,
                lambda: None,
                lambda: None,
                peripherals=None,
                check_app=lambda: None,
                with_stages="query",
                **(opts | changes),
            )

        self.assertEqual(trial().segment_links, (7, 8))
        for changes in (
            {"router_before": None},
            {"router_before": sample(10)},
            {"segment_links": (8, 7)},
            {"expected_startup": bytes(range(16))},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                trial(**changes)

    def test_link_requires_external_startup(self):
        for startup in (None, bytes(16), b"short", bytearray(range(16))):
            with (
                self.subTest(startup=startup),
                self.assertRaisesRegex(ValueError, "external MCU"),
            ):
                service.Trial(
                    None,
                    None,
                    lambda: None,
                    lambda: None,
                    peripherals=None,
                    check_app=lambda: None,
                    segment_links=(7, 8),
                    with_stages="link",
                    expected_startup=startup,
                )

    def setUp(self):
        self.calls = []
        self.errors = {}
        self.signal = threading.Event()

    def step(self, name):
        def call(*, timeout=None):
            if name == "cancel":
                self.assertTrue(self.signal.is_set())
            self.calls.append(name)
            if name in self.errors:
                raise self.errors[name]

        return call

    def trial(self, stuck=False, survivor=None):
        args = {
            name: NS(start=self.step(name + ".start"), close=self.step(name + ".close"))
            for name in set(START + CLOSE)
        }
        args["bridge_recovery"].stop = NS(set=self.step("cancel"))
        if survivor:
            name, field = survivor
            setattr(args[name], field, NS(ident=12, is_alive=lambda: True))
        args["worker"].ident = None
        args["worker"].join = self.step("worker.join")
        args["worker"].is_alive = lambda: stuck
        args["clock"].thread = NS(
            ident=None, join=self.step("clock.join"), is_alive=lambda: False
        )
        args["ipc"].server = NS(server_close=self.step("release"))
        service.run(
            controller=NS(
                stop=self.step("stop"),
                stop_event=self.signal,
                servo_feedback_log=NS(close=self.step("log")),
            ),
            bridge=NS(disconnect=self.step("disconnect")),
            app=NS(run=self.step("app")),
            **args,
        )

    def test_normal(self):
        self.trial()
        self.assertEqual(
            self.calls,
            [n + ".start" for n in START]
            + ["app", "cancel", "stop", "worker.join", "clock.join"]
            + [n + ".close" for n in CLOSE]
            + ["disconnect", "log"],
        )

    def test_partial_startup(self):
        for label in START:
            with self.subTest(label=label):
                self.calls.clear()
                self.signal.clear()
                self.errors = {label + ".start": RuntimeError(label)}
                with self.assertRaisesRegex(RuntimeError, label):
                    self.trial()
                self.assertNotIn("app", self.calls)
                self.assertIn("stop", self.calls)
                self.assertNotIn(label + ".close", self.calls)
                self.assertEqual(
                    "release" in self.calls, START.index(label) <= START.index("ipc")
                )
                self.assertEqual(self.calls[-2:], ["disconnect", "log"])

    def test_cleanup_failures_do_not_mask_the_cause(self):
        for label in ("app", "stop", *(s + ".close" for s in CLOSE), "disconnect"):
            with self.subTest(label=label):
                self.calls.clear()
                self.errors = {label: RuntimeError(label)}
                with self.assertRaisesRegex(RuntimeError, label):
                    self.trial()
                self.assertEqual(self.calls.count("stop"), 1)
                self.assertLess(
                    self.calls.index("stop"), self.calls.index("bridge_recovery.close")
                )
                self.assertEqual(self.calls[-1], "log")
        self.errors = {
            "app": ValueError("primary"),
            "voice.close": RuntimeError("shutdown"),
        }
        with self.assertRaises(Exception) as caught:
            self.trial()
        exc = caught.exception
        errors = (
            exc.exceptions
            if hasattr(exc, "exceptions")
            else (exc, *exc.shutdown_errors)
        )
        self.assertEqual(tuple(self.errors.values()), errors)

    def test_silent_timeout_after_close(self):
        for name, field in (
            ("voice", "thread"),
            ("access", "speech_thread"),
            ("tof", "_thread"),
        ):
            with self.subTest(name=name):
                self.calls.clear()
                self.signal.clear()
                with self.assertRaisesRegex(TimeoutError, name):
                    self.trial(survivor=(name, field))
                self.assertEqual(self.calls[-2:], ["disconnect", "log"])
                self.assertEqual(self.calls.count("stop"), 1)

    def test_readout_rejects_stale_enabled_or_dead_worker(self):
        import time

        c = NS(
            lock=threading.RLock(),
            stop_event=self.signal,
            mode="shadow",
            arm_pending=False,
            last_error="",
            feedback=NS(enabled=False),
            rx_time=0,
        )
        worker = NS(is_alive=lambda: True)
        clock = NS(thread=worker, error=None)
        with self.assertRaisesRegex(RuntimeError, "stale"):
            service.Trial._wait(c, worker, clock)
        c.feedback.enabled = True
        c.rx_time = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "enabled"):
            service.Trial._wait(c, worker, clock)
        worker.is_alive = lambda: False
        with self.assertRaisesRegex(RuntimeError, "worker unavailable"):
            service.Trial._wait(c, worker, clock)

    def test_unfinished_worker_is_an_error(self):
        with self.assertRaisesRegex(TimeoutError, "still alive"):
            self.trial(stuck=True)
        self.assertEqual(self.calls[-2:], ["disconnect", "log"])


class Drain(unittest.TestCase):
    def setUp(self):
        self.q = queue.Queue(maxsize=2)
        self.gate = service.LogDrain(self.q)
        self.w = NS(join=lambda timeout: None, is_alive=lambda: False)

    def test_late_after_timeout_does_not_cross_marker(self):
        self.gate.submit("last")
        self.w.is_alive = lambda: True
        with self.assertRaisesRegex(TimeoutError, "writer still alive"):
            self.gate.close(self.w, 0)
        self.assertFalse(self.gate.submit("late"))
        self.assertEqual(self.gate.late, 1)
        self.assertEqual(self.q.get_nowait(), "last")
        self.assertIsNone(self.q.get_nowait())
        self.w.is_alive = lambda: False
        with self.assertRaisesRegex(RuntimeError, "before closing"):
            self.gate.close(self.w, 0)
        self.gate.drained.set()
        self.gate.close(self.w, 0)
        self.assertTrue(self.q.empty())

    def test_full_consumer_finishes_even_after_owner_times_out(self):
        self.gate.submit(1)
        self.gate.submit(2)
        with self.assertRaises(queue.Full):
            self.gate.submit(3)
        self.w.is_alive = lambda: True
        with self.assertRaisesRegex(TimeoutError, "writer still alive"):
            self.gate.close(self.w, 0)
        self.assertEqual(self.gate.take(), 1)
        self.assertFalse(self.gate.submit(4))
        self.assertEqual(self.gate.take(), 2)
        self.assertIsNone(self.gate.take())
        self.gate.drained.set()
        self.w.is_alive = lambda: False
        self.gate.close(self.w, 0)
        self.assertTrue(self.q.empty())


class LocalLogger(logging.Logger):
    """Match Arduino's standalone loggers, separate even with identical names."""


class LogWatch(unittest.TestCase):
    def setUp(self):
        self.app = NS(logger=LocalLogger("App"))
        self.registry = NS(logger=LocalLogger("Peripherals"))
        self.watch = service.LifecycleLog(self.app, self.registry)
        self.addCleanup(self.watch.close)
        self.watch.attach()

    def test_own_handlers_only(self):
        unrelated = LocalLogger("App")
        unrelated.addHandler(logging.NullHandler())
        unrelated.warning("independent log")
        self.app.logger.info("normal")
        self.watch.check()
        self.registry.logger.warning("unreleased")
        with self.assertRaisesRegex(RuntimeError, "unreleased"):
            self.watch.check()
        self.watch.close()
        self.assertFalse(self.app.logger.handlers or self.registry.logger.handlers)

    def test_ignored_exception_is_rethrown(self):
        try:
            raise OSError("start failed")
        except OSError:
            self.app.logger.exception("hidden")
        with self.assertRaisesRegex(OSError, "start failed"):
            self.watch.check()

    def test_filtered(self):
        self.app.logger.addFilter(lambda _: False)
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            self.watch.check()

    def test_masked_warning(self):
        self.registry.logger.setLevel(logging.ERROR)
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            self.watch.check()

    def test_replaced(self):
        self.app.logger = LocalLogger("App")
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            self.watch.check()

    def test_detached(self):
        self.registry.logger.removeHandler(self.watch)
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            self.watch.check()
