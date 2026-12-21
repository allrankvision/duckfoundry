"""Compare polling and wake-on-send in isolated C3 simulations only."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from pathlib import Path
from unittest.mock import patch


class Case:
    def __init__(self, continuous, pause_ms):
        self.continuous = continuous
        self.pause_ms = pause_ms
        self.last_seq = 183350
        self.result = {}

    def first_page(self):
        start = time.monotonic()
        if self.pause_ms:
            time.sleep(self.pause_ms / 1000)
        self.result["page_ms"] = round(1000 * (time.monotonic() - start), 3)

    def feed(self, controller, receive):
        if self.continuous:
            for i in range(1, 25):
                if controller.stop_event.wait(0.010):
                    break
                self.last_seq = 183350 + i
                receive(self.last_seq, 1803500000 + 10000 * i)

    def audit(self, calls, frames, receipt):
        self.result.update(
            terminal=calls.count("terminal"),
            receipt=receipt,
            last_command=frames[-1] if frames else None,
            disconnected=calls[-1:] == ["disconnect"],
            late="terminal" in calls
            and "pulse" in calls[calls.index("terminal") + 1 :],
        )

    def measure(self, collect, controller, clock, *args, **kwargs):
        with controller.lock:
            start = clock()
            self.result.update(
                start_seq=controller.feedback.seq,
                age_ms=round(1000 * (start - controller.rx_time), 3),
            )
        try:
            return collect(controller, clock, *args, **kwargs)
        finally:
            with controller.lock:
                end = clock()
                self.result.update(
                    end_seq=controller.feedback.seq,
                    end_age_ms=round(1000 * (end - controller.rx_time), 3),
                    elapsed_ms=round(1000 * (end - start), 3),
                )


def child(exe, folder, config):
    import m2_host_timing as timing
    import m2_window_reader as reader
    import verify_m2_owner as owner
    from test_m2_startup_query import run_owner

    cfg = json.loads(config)
    case = Case(cfg["continuous"], cfg["pause_ms"])
    row = case.result
    with contextlib.ExitStack() as stack:
        if not cfg["wake"]:
            # Keep the same producer and tracing overhead. Only change waiting.
            stack.enter_context(
                patch.object(timing.ReadoutSignal, "wait_readout", threading.Event.wait)
            )
        stack.enter_context(
            patch.object(owner, "exercise", partial(owner.exercise, readout_case=case))
        )
        stack.enter_context(
            patch.object(
                reader, "collect_idle", partial(case.measure, reader.collect_idle)
            )
        )
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        try:
            run_owner(exe, Path(folder), "slot", lost=True, slot_fault="generation")
            row["status"] = "complete"
        except RuntimeError as error:
            if str(error) not in (
                "stale feedback",
                "enabled or stale feedback",
                "feedback gap during readout",
            ):
                raise
            row["status"] = str(error)
    if (
        row["terminal"] != 1
        or row["late"]
        or not row["disconnected"]
        or row["last_command"][1]
        or row["receipt"] != (row["status"] == "complete")
    ):
        raise ValueError(row)
    print(json.dumps(cfg | row), flush=True)


def run(repeats=6):
    from test_m2_startup_query import compile_probe

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        exe = compile_probe(root, "slot")
        for i in range(repeats):
            for continuous, pause in ((False, 0), (False, 40), (False, 95), (True, 95)):
                for wake in (False, True) if i % 2 == 0 else (True, False):
                    cfg = {
                        "pair": i,
                        "continuous": continuous,
                        "pause_ms": pause,
                        "wake": wake,
                    }
                    folder = tempfile.mkdtemp(dir=root)
                    subprocess.run(
                        [
                            sys.executable,
                            "-B",
                            "-c",
                            "import sys;sys.path.insert(0,sys.argv[1]);from m2_read_wake import child;child(*sys.argv[2:])",
                            str(Path(__file__).resolve().parent),
                            str(exe),
                            folder,
                            json.dumps(cfg),
                        ],
                        check=True,
                        timeout=30,
                    )


if __name__ == "__main__":
    run()
