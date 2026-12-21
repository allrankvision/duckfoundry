"""Offline C3 shadow harness, one isolated encoder and one reader per trial."""

import json
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import m2_live_export as live
import m2_ring_load as trial
from m2_bounded_export import FAULT_AT, Channel, Refused, rss
from m2_luwu_concurrent import check
from m2_ring_load import Monitor

now = time.monotonic_ns
ORDER = ("normal", "blocked", "eof", "slow", "cancel", "idle")


class Reader(live.Reader):
    def __init__(self, variant, channel):
        super().__init__("packed", variant, channel)
        self.challenge = threading.Event()
        self.duplicates = []
        self.cancel_ns = None
        self.challenger = threading.Thread(target=self.compete, daemon=True)

    def watch(self, lease):
        super().watch(lease)
        if self.variant in ("blocked", "slow", "cancel"):
            self.challenger.start()

    def compete(self):
        if not self.challenge.wait(45):
            return
        time.sleep(0.02)
        for _ in range(32):
            if not self.pipe.lock.locked():
                break
            start = now()
            try:
                self.pipe.exchange(self.owner, {})
                status = "unexpected"
            except Refused as exc:
                status = str(exc)
            self.duplicates.append([status, now() - start])
        if self.variant == "cancel":
            start = now()
            self.pipe.cancel()
            self.cancel_ns = now() - start

    def read_trace(self):
        if not self.ready.wait(45):
            return
        for i in range(live.REQUESTS):
            due = (
                self.takes[live.FIRST - 1][1]
                + (i * live.INTERVAL + 2) * live.stream.NS
                + (i % 4) * 2_000_000
            )
            time.sleep(max(0, (due - now()) / 1e9))
            marks = {"due": due, "rss": rss(), "start": now()}
            cpu = time.thread_time_ns()
            status = "idle"
            if self.variant != "idle":
                if self.pipe.number + 1 == FAULT_AT:
                    self.challenge.set()
                try:
                    body, rows = self.pipe.exchange(self.owner, marks)
                    status = "ok"
                except Refused as exc:
                    status = str(exc)
            marks.update(
                done=now(), reader_cpu=time.thread_time_ns() - cpu, status=status
            )
            if status == "ok":
                marks["size"], marks["sha"] = live.digest(body)
                self.copies.append((marks, rows))
                del body
            self.reads.append(marks)

    def finish(self):
        self.thread.join(2)
        if self.challenger.ident is not None:
            self.challenger.join(1)
        check(
            not self.thread.is_alive()
            and not self.challenger.is_alive()
            and len(self.reads) == live.REQUESTS,
            "incomplete reader",
        )
        check(self.reads[-1]["done"] < self.takes[-1][1], "capture overrun")
        peak = rss()
        result = Monitor.finish(self)
        for marks, rows in self.copies:
            check(
                live.digest(live.encode(rows)) == (marks["size"], marks["sha"]),
                "different JSON",
            )
        result["fault"] = {
            "mode": self.variant,
            "tid": self.thread.native_id,
            "reads": self.reads,
            "duplicates": self.duplicates,
            "cancel_ns": self.cancel_ns,
            "boot": self.pipe.start_rss,
            "peak": peak,
        }
        return result


def worker(root, output, mode):
    channel = Channel(mode)
    try:
        with patch.object(trial, "Monitor", lambda m: Reader(mode, channel)):
            trial.worker(root, output, "packed")
    finally:
        channel.close()
    path = output / "record.json"
    data = json.loads(path.read_bytes())
    data["storage_probe"]["fault"]["returncode"] = channel.proc.returncode
    path.write_text(json.dumps(data))


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir()
    for mode in ORDER:
        print(mode, flush=True)
        live.stream.run(
            folder / mode, "lite", False, measure=True, storage=mode + "+bounded"
        )
