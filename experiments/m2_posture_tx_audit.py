"""Offline, conditional time bounds for already recorded posture_tx events.

Requires one uninterrupted host process, transport session and MCU boot, one
writer, non-reused command identities, matching firmware semantics, immutable
feedback/tx records in lock order and a single advancing host monotonic clock.
No suspension or replay. None of this provenance can be proved from these
fields alone. This module never converts a bound into a measured transport
delay, authorizes motion, or assigns identity to an unacknowledged packet.

DQS2.command_seq is a retained field. A newly accepted command is processed
before the MCU takes the matching state sample. A preceding timestamp just
before notify is therefore no later than the MCU sample in physical order.
Both endpoints of the reported bound are host monotonic times. No offset is
fitted. IMU samples taken before the ack state require an older causal anchor.
"""

from collections import deque

U32 = 1 << 32
HALF = U32 // 2
LIMIT_US = 75_000
SOURCE_KEYS = ("seq", "sample_us", "imu_us", "command_seq")


def _uint(v):
    return type(v) is int and 0 <= v < U32


def _ns(v):
    return type(v) is int and v >= 0


def _dt(a, b):
    return (a - b) % U32


def _age_us(now_ns, send_ns):
    # Report the outward-rounded bound, never truncate at a cutoff.
    return (now_ns - send_ns + 999) // 1000


def audit(events, *, session):
    """Analyze a complete acquisition, retaining the unanchored pre-roll.

    The first relevant event must be feedback. Earlier unobserved activity
    cannot establish an anchor. Unmatched ACK changes retire older anchors.
    Stale rows keep their sample upper bound, but get no fresh IMU bound.
    A discontinuity invalidates the audit rather than stitching two runs.
    Callers may use this to audit timing only. It does not inspect alarms,
    support, power or safety. Never copy a result into transport_us.
    """
    if type(session) is not str or not session.strip():
        raise ValueError("missing acquisition identity")
    epoch = last_host = last_fb = base = None
    last_tx = 0
    ack = 0
    counter = 0
    pending = {}
    anchors = deque()
    points = []
    linked = unknown = emitted = superseded = referenced = 0
    for e in events:
        if type(e) is not dict or type(e.get("kind")) is not str:
            raise ValueError("invalid event")
        kind = e["kind"]
        if kind not in ("posture_tx", "feedback"):
            continue
        if e.get("session", session) != session or not _uint(e.get("epoch")):
            raise ValueError("identity")
        if epoch is None:
            epoch = e["epoch"]
        if e["epoch"] != epoch:
            raise ValueError("epoch changed")
        q = e.get("command_seq")
        ns = e.get("ns")
        if not _uint(q) or not _ns(ns) or (last_host is not None and ns <= last_host):
            raise ValueError("invalid sequence or host order")
        if kind == "posture_tx":
            if last_fb is None:
                raise ValueError("missing earlier feedback")
            # Optional on older journals and dispatches without a posture
            # input (e.g. disarm). Never infer a missing input from proximity.
            if "source_feedback" in e:
                source = e["source_feedback"]
                if (
                    type(source) is not dict
                    or len(source) != len(SOURCE_KEYS)
                    or any(
                        not _uint(source.get(k)) or source[k] != last_fb[k]
                        for k in SOURCE_KEYS
                    )
                ):
                    raise ValueError("inconsistent source feedback")
                referenced += 1
            pre = e.get("send_ns")
            if not _ns(pre) or not last_host <= pre <= ns:
                raise ValueError("send interval")
            number = _dt(q, base)
            if not max(last_tx, ack) < number < HALF:
                raise ValueError("reused or unordered command")
            last_tx = number
            pending[number] = pre
            emitted += 1
            last_host = ns
            continue

        if "transport_us" in e:
            raise ValueError("separate measured and conditional records")
        if not all(_uint(e.get(k)) for k in ("seq", "sample_us", "imu_us")):
            raise ValueError("feedback identity")
        sample = e["sample_us"]
        if last_fb is None:
            base = q
        else:
            step = _dt(sample, last_fb["sample_us"])
            counter += step
            if (
                _dt(e["seq"], last_fb["seq"]) != 1
                or not 0 < step < LIMIT_US
                or counter >= HALF
                or ns - last_fb["ns"] >= LIMIT_US * 1000
            ):
                raise ValueError("feedback discontinuity")
            n = _dt(q, base)
            if not ack <= n < HALF:
                raise ValueError("ack moved backwards")
            if n != ack:
                ack = n
                if n in pending:
                    pre = pending.pop(n)
                    anchors.append((pre, counter, q))
                    linked += 1
                else:
                    # A retained or unlogged value cannot start a new bound.
                    anchors.clear()
                    unknown += 1
                for old in [i for i in pending if i < n]:
                    pending.pop(old)
                    superseded += 1
        last_host = ns
        last_fb = e
        # Keep the most recent expired anchor for its descriptive upper
        # bound, with no ability to claim a fresh observation.
        while len(anchors) > 1 and _age_us(ns, anchors[0][0]) >= LIMIT_US:
            anchors.popleft()
        anchor = anchors[-1] if anchors else None
        upper = _age_us(ns, anchor[0]) if anchor else None
        lag = _dt(sample, e["imu_us"])
        joint = None
        if e.get("imu_ok") is True and lag < LIMIT_US:
            for pre, stamp, number in reversed(anchors):
                # Strict ordering is necessary even with 1 us quantization.
                if stamp < counter - lag and _age_us(ns, pre) < LIMIT_US:
                    joint = (number, _age_us(ns, pre))
                    break
        points.append(
            {
                "seq": e["seq"],
                "ack": q,
                "sample_upper_us": upper,
                "sample_and_imu_upper_us": joint[1] if joint else None,
                "joint_anchor_command": joint[0] if joint else None,
            }
        )
    if not points:
        raise ValueError("no feedback")
    result = {
        "kind": "conditional_causal_upper_bounds",
        "provenance_authenticated": False,
        "hardware_clearance": False,
        "real_acceptance": False,
        "tx_logged": emitted,
        "tx_acked": linked,
        "unknown_ack_changes": unknown,
        "pending_tx": len(pending),
        "superseded_tx": superseded,
        "bounds": points,
    }
    # Old saved reports are rechecked by exact equality. Preserve their
    # original shape whenever there are no recorded input references.
    if referenced:
        result["tx_with_source_feedback"] = referenced
        result["tx_without_source_feedback"] = emitted - referenced
    return result
