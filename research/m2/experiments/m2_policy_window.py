"""Bounded offline measurement of the pinned M2 Controller.run loop.

Only the temporary shadow replay host is instrumented. No affinity changes,
scheduler changes, I/O in the timed loop or transport to an actual robot.
"""

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from bisect import bisect_left
from collections import Counter, defaultdict
from pathlib import Path

import m2_lease_timing as timing
import m2_luwu_concurrent_review as audit
from m2_luwu_concurrent import check, measure, rows, summary
from m2_luwu_host import replace_once

PERIOD = 20_000_000
ORDER = (
    ("full", "lite+", "full+", "lite"),
    ("lite+", "lite", "full", "full+"),
    ("lite", "full+", "lite+", "full"),
    ("full+", "full", "lite", "lite+"),
)


def instrument_run(raw):
    src = raw.decode()
    anchor = "        deadline = time.monotonic()\n"
    src = replace_once(src, anchor, "        self._m2_probe.begin()\n" + anchor)
    src = replace_once(
        src,
        "                self.step()\n",
        "                self._m2_probe.enter(deadline, self.loop_missed)\n"
        "                try:\n"
        "                    self.step()\n"
        "                finally:\n"
        "                    self._m2_probe.leave()\n",
    )
    anchor = "            self.stop_event.wait(max(0.0,deadline-time.monotonic()))\n"
    src = replace_once(src, anchor, anchor + "        self._m2_probe.finish()\n")
    compile(src, "controller.py", "exec")
    return src.encode()


def counters(tid, root=Path("/proc/thread-self")):
    try:
        prefix, suffix = (root / "stat").read_bytes().rsplit(b") ", 1)
        # comm can contain spaces and parentheses. First field after it is state (3).
        birth = int(suffix.split()[19])
        runtime, waiting, slices = map(int, (root / "schedstat").read_bytes().split())
        if (
            int(prefix.split(b" ", 1)[0]) != tid
            or min(runtime, waiting, slices, birth) < 0
        ):
            return None
        return [birth, runtime, waiting, slices]
    except (OSError, ValueError, IndexError):
        return None


def delta(start, end):
    if start is None or end is None or start[0] != end[0]:
        return None
    cpu, wait, slices = [b - a for a, b in zip(start[1:], end[1:], strict=True)]
    if cpu <= 0 or wait < 0 or slices <= 0:
        return None
    # A zero wait can also mean kernel delay accounting is disabled.
    return {"cpu_ns": cpu, "runqueue_ns": wait or None, "slices": slices}


class Window:
    def __init__(self, limit):
        self.limit = limit
        self.samples = []
        self.error = None
        self.worker = self.tid = self.active = self.start = self.end = None
        self.done = False

    def identity(self):
        return (
            self.worker is threading.current_thread()
            and self.worker.native_id == self.tid == threading.get_native_id()
        )

    def begin(self):
        self.tid = threading.get_native_id()
        if self.done or self.samples or not self.identity():
            self.error = "wrong worker"
            return
        self.start = counters(self.tid)

    def enter(self, deadline, missed):
        if self.error:
            return
        if (
            self.done
            or self.active is not None
            or not self.identity()
            or len(self.samples) >= self.limit
        ):
            self.error = "window identity, nesting or capacity"
            return
        self.active = (
            round(deadline * 1e9),
            missed,
            time.monotonic_ns(),
            time.thread_time_ns(),
        )

    def leave(self):
        if self.error:
            return
        cpu = time.thread_time_ns()
        wall = time.monotonic_ns()
        if self.active is None or not self.identity():
            self.error = "unpaired sample"
            return
        self.samples.append((*self.active, cpu, wall))
        self.active = None

    def finish(self):
        if not self.identity() or self.active is not None or self.done:
            self.error = "unfinished or wrong worker"
            return
        self.end = counters(self.tid)
        self.done = True

    def record(self):
        check(
            self.done and not self.error and self.samples,
            self.error or "missing window",
        )
        return {
            "tid": self.tid,
            "pid": os.getpid(),
            "start": self.start,
            "end": self.end,
            "samples": self.samples,
        }


def worker(folder, label, ticks):
    probe = Window(ticks) if label.endswith("+") else None
    measure(folder, label.rstrip("+"), ticks, standalone=True, policy_probe=probe)
    if probe:
        (folder / "window.json").write_text(json.dumps(probe.record()))


def run(root, ticks):
    rows(ticks)
    root.mkdir()
    for i, block in enumerate(ORDER):
        for label in block:
            folder = root / f"{i}-{label}"
            code = (
                "import sys; sys.path.insert(0,sys.argv[1]); from pathlib import Path; "
                "from m2_policy_window import worker; worker(Path(sys.argv[2]),sys.argv[3],int(sys.argv[4]))"
            )
            with folder.with_suffix(".log").open("xb") as f:
                subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-c",
                        code,
                        str(Path(__file__).resolve().parent),
                        folder,
                        label,
                        str(ticks),
                    ],
                    stdout=f,
                    stderr=subprocess.STDOUT,
                    check=True,
                    timeout=ticks * 0.01 + 25,
                )


def analyze(record, submits, locks, warms, result):
    """Relate the actual loop deadline to the step, submission and lock timeline."""
    samples = record["samples"]
    check(
        record["tid"] > 0 and record["pid"] > 0 and len(samples) == len(submits) > 0,
        "identity or step count",
    )
    data = defaultdict(list)
    first = samples[0][0]
    previous = prev_cpu = prior_missed = 0
    lock_i = warm_i = 0
    for i, ((due, missed, start, cpu0, cpu1, end), (_, source, submit)) in enumerate(
        zip(samples, submits, strict=True)
    ):
        check(
            previous <= start <= submit <= end and prev_cpu <= cpu0 <= cpu1,
            "clock or submission",
        )
        check(
            prior_missed <= missed <= result["missed_whole_run"]
            and (i or missed == 0)
            and abs(due - first - (i + missed) * PERIOD) <= 1000,
            "loop phase",
        )
        entry = overlap = hits = 0
        while lock_i < len(locks) and locks[lock_i][1] < end:
            name, a, b, c = locks[lock_i]
            if name == "policy50" and a >= start:
                check(a <= b <= c <= end, "cross-step lock")
                entry += b - a
                hits += 1
                j = lock_i - 1
                while j >= 0 and locks[j][3] > a:
                    role, _, lo, hi = locks[j]
                    if role == "voice-motion-lease":
                        overlap += hi - max(lo, a)
                    j -= 1
            lock_i += 1
        check(hits and 0 <= overlap <= entry <= end - start, "step locks")
        while warm_i < len(warms) and warms[warm_i][0] < start:
            a, b = warms[warm_i]
            check(previous <= a <= b <= start, "warm outside gap")
            warm_i += 1
        if result["cut"] <= submit < result["end"]:
            data["step"].append(end - start)
            data["cpu"].append(cpu1 - cpu0)
            data["entry"].append(entry)
            data["lease_overlap"].append(overlap)
            data["late"].append(max(0, start - due))
            data["early"].append(max(0, due - start))
            data["pre_submit"].append(submit - start)
            data["warm_late"].append(
                max(0, warms[warm_i - 1][1] - due) if warm_i else 0
            )
        previous, prev_cpu, prior_missed = end, cpu1, missed
    check(all(a >= previous and a <= b for a, b in warms[warm_i:]), "warm at end")
    return data


def source_phase(rx, submits, locks, result):
    """Only for this pinned shadow path. Read feedback in the third of five
    outer step locks. The warm callback may take an extra lock between steps.
    """
    policy = [(lo, hi) for role, _, lo, hi in locks if role == "policy50"]
    ends = [hi for _, hi in policy]
    received = [(lo, hi) for role, _, lo, hi in locks if role == "MainThread"]
    times = {due: span for (_, due, _, _), span in zip(rx, received, strict=True)}
    counts = Counter()
    prev = -1
    for _, source, submit in submits:
        i = bisect_left(ends, submit)
        check(
            i - prev in (5, 6) and i < len(policy) and policy[i][0] <= submit,
            "shadow lock sequence",
        )
        prev = i
        take, release = policy[i - 2]
        check(times[source][1] <= take, "sample not received")
        if not result["cut"] <= submit < result["end"]:
            continue
        next_due = source + 10_000_000
        if next_due not in times:
            check(next_due > result["end"], "missing next source")
            counts["unobserved"] += 1
            continue
        begin, end = times[next_due]
        if end <= take:
            counts["available_at_sample"] += 1
        elif submit < next_due:
            counts["under_period"] += 1
        elif begin >= submit:
            counts["not_locked_by_submit"] += 1
        else:
            check(release <= begin <= end <= submit, "inconsistent sample lock")
            counts["after_sample"] += 1
    return counts


def review(root, ticks):
    rows(ticks)
    report = {}
    for label in ORDER[0]:
        arm = label.rstrip("+")
        enabled = label.endswith("+")
        pins = timing.build.inventory(timing.sources(arm, instrument=enabled))
        pooled = defaultdict(list)
        blocks = []
        for i in range(len(ORDER)):
            folder = root / f"{i}-{label}"
            log = folder.with_suffix(".log").read_text()
            check(
                not any(
                    s in log
                    for s in (
                        "[motion-access]",
                        "[speech-mouth]",
                        "Exception in thread",
                        "Traceback",
                    )
                ),
                "worker exception",
            )
            streams, r = audit.verify(folder, arm, ticks, pins)
            window = folder / "window.json"
            check(window.exists() == enabled, "probe mismatch")
            block = {"missed": r["missed_whole_run"], "steps": r["disarm"]}
            block["source_phase"] = source_phase(
                audit.parse(folder, "receive"),
                audit.parse(folder, "submit"),
                audit.parse(folder, "locks"),
                r,
            )
            if enabled:
                obj = json.loads(window.read_text())
                streams.update(
                    analyze(
                        obj,
                        audit.parse(folder, "submit"),
                        audit.parse(folder, "locks"),
                        audit.parse(folder, "warm"),
                        r,
                    )
                )
                block["schedstat"] = delta(obj["start"], obj["end"])
            for k, v in streams.items():
                pooled[k].extend(v)
            block["p99_us"] = {k: summary(v)["p99"] for k, v in streams.items()}
            blocks.append(block)
        stats = {
            "blocks": blocks,
            "source_phase": dict(sum((b["source_phase"] for b in blocks), Counter())),
            "us": {k: summary(v) for k, v in pooled.items()},
            "over75": sum(v >= 75_000_000 for v in pooled["source"]),
            "missed": sum(b["missed"] for b in blocks),
        }
        if enabled:
            stats.update(
                negative_residual=sum(
                    a < b for a, b in zip(pooled["step"], pooled["cpu"], strict=True)
                ),
                late_over_step=sum(
                    a > b for a, b in zip(pooled["late"], pooled["step"], strict=True)
                ),
                lease_hits=sum(v > 0 for v in pooled["lease_overlap"]),
                warm_overruns=sum(v > 0 for v in pooled["warm_late"]),
            )
        report[label] = stats
    return {"order": ORDER, "ticks": ticks, "arms": report, "hardware_clearance": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ticks", type=int, default=400)
    parser.add_argument("--review", action="store_true")
    args = parser.parse_args()
    if not args.review:
        run(args.folder, args.ticks)
    print(json.dumps(review(args.folder, args.ticks), indent=2))
