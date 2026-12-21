"""One measured CPU pulse inside the private DISARM simulator."""

import time
from contextlib import nullcontext

CASES = ("policy_cpu", "rx_cpu", "locked_cpu")


def pulse(case, controller, source, hold):
    if case not in CASES or not 1 <= hold <= 150:
        raise ValueError("CPU pulse")
    lock = controller.lock
    cycle = controller.trace_cycle if case == "policy_cpu" else 0
    request = time.monotonic_ns()
    with lock if case == "locked_cpu" else nullcontext():
        held = lock._is_owned()
        if held != (case == "locked_cpu"):
            raise ValueError("wrong CPU pulse lock")
        begin = time.monotonic_ns()
        start = time.thread_time_ns()
        target = hold * 1_000_000
        # Normal Python switching stays enabled. Charge only this thread's
        # CPU time, not wall time spent waiting to run or acquire a lock.
        batches = 0
        value = source
        while (spent := time.thread_time_ns() - start) < target:
            for _ in range(128):
                value = (value * 33 + 1) & 65535
            batches += 1
            if batches % 256 == 0 and time.monotonic_ns() - begin > 2_000_000_000:
                raise TimeoutError("CPU pulse")
        end = time.monotonic_ns()
    return {
        "case": case,
        "source": source,
        "cycle": cycle,
        "held": held,
        "request": request,
        "begin": begin,
        "end": end,
        "released": time.monotonic_ns(),
        "thread_ns": spent,
        "batches": batches,
        "value": value,
    }


def validate(marker, data, compute):
    case = data["case"]
    if case not in CASES:
        if marker is not None:
            raise ValueError("unexpected CPU pulse")
        return
    if not isinstance(marker, dict) or marker.get("case") != case:
        raise ValueError("CPU pulse identity")
    for field in (
        "source",
        "cycle",
        "request",
        "begin",
        "end",
        "released",
        "thread_ns",
        "batches",
        "value",
    ):
        if type(marker.get(field)) is not int:
            raise ValueError("CPU pulse field")
    m = marker
    seq = m["source"]
    n = m["batches"]
    # After 2^16 steps the recurrence returns to its starting value.
    if not 0 < n < 100_000_000:
        raise ValueError("CPU pulse count")
    value = seq
    for _ in range(128 * (n % 512)):
        value = (value * 33 + 1) & 65535
    if not (
        value == m["value"]
        and m["held"] is (case == "locked_cpu")
        and data["stall_ms"] * 1_000_000
        <= m["thread_ns"]
        <= m["end"] - m["begin"] + 10_000
        and data["trigger_seq"] <= seq <= 3063
    ):
        raise ValueError("CPU budget or lock")
    if case == "policy_cpu":
        if m["cycle"] not in compute:
            raise ValueError("CPU pulse cycle")
        _, _, start, end, cpu = compute[m["cycle"]]
        if m["thread_ns"] > cpu:
            raise ValueError("CPU pulse outside inference")
    else:
        if m["cycle"] or seq != data["trigger_seq"]:
            raise ValueError("CPU pulse source")
        ((_, _, start, end),) = [r for r in data["handlers"] if r[0] == seq]
    if not start <= m["request"] <= m["begin"] < m["end"] <= m["released"] <= end:
        raise ValueError("CPU pulse interval")
