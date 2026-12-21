"""Replay a stalled memory UART in a child process. No devices or real stop."""

import json
import os
import select
import subprocess
import tempfile
import time
from pathlib import Path

from m2_progress_probe import Progress
from test_m2_disarm_bus import ATOMIC

HERE = Path(__file__).resolve().parent
now = time.monotonic_ns
MS = 1000000
BUDGET = 75 * MS  # Synthetic timing comparison only, not a physical limit.


def build(folder):
    header = folder / "zephyr/sys/atomic.h"
    header.parent.mkdir(parents=True)
    header.write_text(ATOMIC)
    exe = folder / "probe"
    subprocess.run(
        [
            os.getenv("CXX", "c++"),
            "-std=c++17",
            "-DM2_OFFLINE_REPLAY",
            "-I",
            folder,
            HERE / "m2_progress_probe.cpp",
            "-o",
            exe,
        ],
        check=True,
    )
    return exe


def receive(pipe, deadline):
    line = bytearray()
    while len(line) < 96:
        left = deadline - now()
        if left <= 0 or not select.select([pipe], [], [], left / 1e9)[0]:
            return None
        b = os.read(pipe.fileno(), 1)
        if not b:
            raise EOFError("probe exited")
        if b == b"\n":
            return line.decode("ascii")
        line.extend(b)
    raise ValueError("oversize response")


def trial(exe, run, site, delay_ms=0, pause_ms=0, partial=0):
    with subprocess.Popen(
        [exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
    ) as child:

        def send(*words):
            data = (" ".join(map(str, words)) + "\n").encode()
            if child.stdin.write(data) != len(data):
                raise OSError("probe request")

        def line():
            value = receive(child.stdout, now() + 1000 * MS)
            if value is None:
                raise TimeoutError("fixture")
            return value

        def reply(text):
            a, b, c = map(int, text.split())
            return a, b, c == 1

        try:
            # Exclude process creation and dynamic loading from the trial.
            send(run, 0, 0, 0)
            if reply(line()) != (run, 0, True):
                raise RuntimeError("fixture startup")
            t0 = now()
            p = Progress(run, t0, BUDGET)
            send(*p.issue(t0), -site if delay_ms else 0, 0)
            if not select.select([child.stdout], [], [], 1)[0]:
                raise TimeoutError("first reply")
            queued = now()
            first = reply(line())
            if delay_ms:
                if line() != f"blocked {site}":
                    raise RuntimeError("missing stall")
                entered = now()
                time.sleep(delay_ms / 1000)
            seen = now()
            if not p.complete(seen, *first):
                raise RuntimeError("late setup response")
            # The receipt-based comparison gives an old completion a fresh budget.
            receipt_due = seen + BUDGET
            if not delay_ms:
                send(*p.issue(now()), site, partial)
            if site:
                if not delay_ms:
                    if line() != f"blocked {site}":
                        raise RuntimeError("wrong injection")
                    entered = now()
                if entered >= p.due:
                    raise RuntimeError("late injection")
                if pause_ms:
                    time.sleep(pause_ms / 1000)
                while p.check(now()):
                    if receive(child.stdout, p.due) is not None:
                        raise RuntimeError("unexpected progress")
                detected = p.detected
                send(1)
                if delay_ms:
                    # Only test recovery after the observer has latched a fault.
                    send(run, 2, 0, 0)
                resumed = reply(line())
                if resumed != (run, 2, True) or p.complete(now(), *resumed):
                    raise RuntimeError("late recovery")
            else:
                second = reply(line())
                p.complete(now(), *second)
                entered = detected = None

            def us(t):
                return (t - t0) // 1000 if t is not None else None

            return {
                "run": run,
                "site": site,
                "delay_ms": delay_ms,
                "pause_ms": pause_ms,
                "partial": partial,
                "queued_us": us(queued),
                "seen_us": us(seen),
                "blocked_us": us(entered),
                "detected_us": us(detected),
                "receipt_due_us": us(receipt_due),
                "fault": p.fault,
                "independent_stop_verified": False,
                "physical_release_verified": False,
                "hardware_clearance": False,
            }
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
                raise
            if child.returncode:
                raise RuntimeError("worker failed")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        exe = build(Path(tmp))
        cases = [
            (s, d, p, 0) for s in range(1, 5) for d, p in [(0, 0), (50, 0), (0, 100)]
        ]
        cases.extend([(0, 0, 0, x) for x in [0, 1, 3]])
        for run, args in enumerate(cases * 3, 1):
            row = trial(exe, run, *args)
            if row["fault"] != (
                "expired" if args[0] else "worker" if args[3] else None
            ):
                raise RuntimeError(row)
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
