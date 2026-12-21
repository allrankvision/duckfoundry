"""Cross-process host-only checks against the pinned output and release paths."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from m2_progress_probe import Progress
from m2_tx_trip import HERE, source


def instrument():
    code = source(True)
    for a, b in [
        (
            "runtime.stop(reason);phase=8;",
            "page->fault(reason,words[35]);runtime.stop(reason);phase=8;",
        ),
        (
            "k_mutex_lock(&motorsMu,K_FOREVER);",
            "page->mark(GoalLock);k_mutex_lock(&motorsMu,K_FOREVER);",
        ),
        (
            "if(Serial1.write(prefixFF",
            "page->mark(fun==0x83?GoalWrite:OffWrite);if(Serial1.write(prefixFF",
        ),
        (
            "Serial1.flush();++writes;",
            "page->mark(GoalFlush);Serial1.flush();++writes;",
        ),
        (
            "enabled ? 1 : 0);\n  Serial1.flush();",
            "enabled ? 1 : 0);\n  page->mark(OffFlush);Serial1.flush();",
        ),
    ]:
        if code.count(a) != 1:
            raise ValueError(a)
        code = code.replace(a, b)
    return code


def replay(sanitize=False):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / "pinned_trip.h").write_text(instrument())
        exe = path / "watch"
        flags = (
            ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            if sanitize
            else []
        )
        subprocess.run(
            [
                "clang++",
                "-std=c++17",
                "-DM2_OFFLINE_REPLAY",
                "-O1",
                *flags,
                "-I",
                tmp,
                HERE / "m2_tx_observer.cpp",
                "-o",
                exe,
            ],
            check=True,
        )
        output = subprocess.check_output([exe], text=True, timeout=30)
    for line in output.splitlines():
        run, site, missing, joint, short, delay, at, entered, stage, reason, mask = map(
            int, line.split()
        )
        probe = Progress(run, 0, 75000000)
        request = probe.issue(0)
        if delay and (
            probe.complete(at * 1000, *request, True) or probe.fault != "expired"
        ):
            raise ValueError("late receipt")
        yield {
            "run": run,
            "site": site,
            "missing": missing,
            "joint_index": joint,
            "short": short,
            "delay_us": delay,
            "observed_us": at,
            "entered_us": entered,
            "stage": stage,
            "reason": reason,
            "mask": mask,
            **probe.report(),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sanitize", action="store_true")
    for item in replay(parser.parse_args().sanitize):
        print(json.dumps(item))
