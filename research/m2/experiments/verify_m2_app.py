"""Local-only integration with hash-pinned upstream App and peripheral registry.

Supply an offline directory with upstream.py and registry.py from the commit
documented below. Never import the installed Arduino bundle or an app launcher.
"""

import argparse
import hashlib
import signal
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from types import ModuleType

from m2_host_timing import require

# arduino/app-bricks-py 95c43a8f69aa96a888b05aaff71bae928f739717
PINS = {
    "logger.py": "fe95681c17828c42cd4968e6ee137be0a9583b2defc731063d914a076c7feaac",
    "upstream.py": "7edef1c13a537959c13af03614558a58d00d1a2328a9b036b8c7470ed8d31b3b",
    "registry.py": "8515ffe4808ef10d4fdd5a94e378d09d4a691c0a6244dd76bef62d929f77852b",
}


# github.com/arduino/app-bricks-py/tree/bricks/0.13.1/src/arduino/app_utils
# This profile is a comparison target. Never widen the deployment allowlist.
BRICKS_0131 = {
    "app.py": "f03d1b5e2c5eb00c1d9a383ef92f90e823b77843df2f5912e57800e703357004",
    "logger.py": "8c559bd94496a77ea1ee19a048fdbb6c342b9f4d02b119a7870bc950f3d302b8",
    "peripheral_registry.py": PINS["registry.py"],
    "utils.py": "0657cf4b03ea9f3c7ff5fce9090a60ef34057bb41879b0326fca0eae7626d99f",
}


def load(root, *, bricks_0131=False):
    pins = BRICKS_0131 if bricks_0131 else PINS
    content = {name: (root / name).read_bytes() for name in pins}
    for name, digest in pins.items():
        require(hashlib.sha256(content[name]).hexdigest() == digest, "wrong upstream snapshot")

    def module(name):
        obj = ModuleType(name)
        sys.modules[name] = obj
        return obj

    pkg = module("_offline_utils")
    pkg.__path__ = []
    module(pkg.__name__ + ".errors").report_exception = lambda exc, *args: (
        sys.excepthook(type(exc), exc, exc.__traceback__)
    )

    def source(name, filename):
        raw = content[filename]
        m = module(pkg.__name__ + "." + name)
        m.__package__ = pkg.__name__
        exec(compile(raw, filename, "exec"), vars(m))  # noqa: S102 - exact upstream pins only
        return m

    pkg.logger = source("logger", "logger.py")
    if bricks_0131:
        pkg.utils = source("utils", "utils.py")
    pkg.peripheral_registry = source(
        "peripheral_registry", "peripheral_registry.py" if bricks_0131 else "registry.py"
    )
    upstream = source("app", "app.py" if bricks_0131 else "upstream.py")

    def framework(brick, failure):

        application = upstream.AppController()
        application.register(brick)
        peripherals = pkg.peripheral_registry.PeripheralRegistry()

        class Peripheral:
            def stop(self):
                self.closed = True
                if failure == "peripheral exception":
                    raise OSError("failed release")

        peripheral = Peripheral()
        peripheral.closed = False
        peripherals.register(peripheral)

        def check(*, stopped):

            require(
                peripheral.closed == stopped,
                "wrong peripheral cleanup order",
            )

        return application, peripherals, check

    return upstream.App, framework


def counterexample(app, cause="iteration"):
    class Brick:
        def stop(self):
            print("brick stopped", flush=True)

    app.register(Brick())

    def finish():
        if cause == "signal":
            signal.raise_signal(signal.SIGTERM)
            raise AssertionError("ignored signal")
        raise StopIteration

    try:
        app.run(user_loop=finish)
    finally:
        print("outer finally", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("trial", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("--bricks-0131", action="store_true")
    parser.add_argument("--child", nargs="?", const="iteration", choices=("iteration", "signal"))
    args = parser.parse_args()
    app, framework = load(args.source, bricks_0131=args.bricks_0131)
    if args.child:
        counterexample(app, args.child)
        print("run returned", flush=True)
        sys.exit(0)
    profile = ["--bricks-0131"] if args.bricks_0131 else []
    for cause in ("iteration", "signal"):
        child = subprocess.run(
            [sys.executable, "-B", __file__, args.trial, args.source, *profile, "--child", cause],
            capture_output=True,
            timeout=6,
            check=False,
        )
        returned = args.bricks_0131 and cause == "iteration"
        lines = child.stdout.splitlines()
        stopped = lines.count(b"brick stopped")
        final = lines.count(b"outer finally")
        print(cause, "exit", child.returncode, "stop", stopped, "finally", final, flush=True)
        require(
            child.returncode == (0 if returned else 143) and stopped == 1
            and final == int(args.bricks_0131) and lines.count(b"run returned") == int(returned),
            "unexpected child termination",
        )
    import m2_shadow_load as shadow
    from verify_m2_owner import exercise

    with ExitStack() as stack:
        lib = shadow.runtime(stack, args.trial, owner=True)
        for fault in (
            "",
            "version",
            "disconnect",
            "app",
            "stop brick",
            "close voice",
            "signal 15",
            "brick timeout",
            "peripheral exception",
            "stalled probe",
            "active recovery",
        ):
            exercise(lib, fault, framework)
