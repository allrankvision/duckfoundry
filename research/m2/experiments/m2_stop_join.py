"""Cross-check a complete yaw01 UART episode against an independent edge log.

The supplied manifest must identify the same external trigger in both clocks.
No offset fitting. Input is 1 Mbit/s 8N1, TX idle high; the observation wire
is MCU TX with optional, separately observed reply-only RX. Compatible
timing cannot prove provenance, matching payloads or physical stop.
"""

import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from . import m2_off_wire as wire
    from . import m2_stop_edges as edges
else:
    import m2_off_wire as wire
    import m2_stop_edges as edges

require = wire.require
number = wire.number


def _expected(rows, line):
    for row in rows:
        start = row["start_us"]
        require(row["stop_us"] - start == 10, "not_1Mbps_8N1")
        if row["direction"] != line:
            continue
        # Start bit, eight data bits LSB first, then the high stop bit.
        bits = (row["value"] << 1) | 512
        changes = bits ^ ((bits << 1) | 1)
        for i in range(10):
            if changes & (1 << i):
                yield start + i, str((bits >> i) & 1)


def _actual(raw, meta, trigger, line):
    prev = None
    for t, _, values in edges._parse(raw, meta):
        bit = values[1 if line == "tx" else -1]
        if t >= trigger:
            require(bit != "?", line + "_unknown")
            if t == trigger:
                require(prev == "1", line + "_not_idle")
            if prev != bit:
                yield t - trigger, bit
        prev = bit


def _check(uart, raw, meta, manifest):
    serial = json.loads(uart)
    settings = json.loads(meta)
    for name, blob in (("wire", uart), ("edges", raw), ("metadata", meta)):
        require(
            hashlib.sha256(blob).hexdigest() == manifest[name + "_sha256"],
            "changed_" + name,
        )
    w = wire.review(serial)
    e = edges.review(raw, settings)
    require("invalid" not in w, "invalid_uart")
    require("invalid" not in e, "invalid_edges")
    require(
        (w["kind"], e["kind"])
        in (("synthetic", "synthetic"), ("independent_uart", "external_edges")),
        "mixed_sources",
    )
    require(
        manifest["capture"] == w["capture"] == e["capture"]
        and number(manifest["epoch"]) == w["epoch"]
        and number(manifest["window_seq"]) == w["window_seq"],
        "different_capture",
    )
    rx_present = settings.get("rx_mode") == "reply_only"
    require(
        manifest["format"]
        == ("1Mbps_8N1_MCU_TX_REPLY_RX" if rx_present else "1Mbps_8N1_MCU_TX")
        and type(manifest["anchor_evidence"]) is str
        and manifest["anchor_evidence"].strip(),
        "missing_anchor",
    )
    start = number(manifest["trigger_wire_us"])
    trigger = number(manifest["trigger_observer_us"])
    require(
        trigger == e["trigger_us"] and serial["start_us"] <= start <= w["off_us"][0],
        "bad_anchor",
    )
    error = (
        number(manifest["sync_bound_us"])
        + e["relative_error_bound_us"]
        + w["relative_error_bound_us"]
    )
    end = w["stop_us"] - start
    require(end + error <= e["end_us"] - trigger, "short_edge_window")
    require(w["off_us"][0] - start > error, "broadcast_order_uncertain")
    residuals = []
    signals = {}
    for line in ("tx", "rx") if rx_present else ("tx",):
        actual = list(_actual(raw, settings, trigger, line))
        expected = list(_expected(serial["bytes"], line))
        if expected:
            require(expected[-1][0] - start + error < end, "short_uart_tail")
        observed = [(t, v) for t, v in actual if t <= end + error]
        require(len(observed) == len(expected), line + "_edge_count")
        signals[line + "_edges"] = len(observed)
        signals["later_" + line + "_edges"] = len(actual) - len(observed)
        for (t, v), (stamp, bit) in zip(observed, expected, strict=True):
            require(bit == v, line + "_polarity")
            residuals.append(t - (stamp - start))
        require(max(map(abs, residuals)) <= error, line + "_outside_anchor")
        require(
            max(residuals) - min(residuals)
            <= e["relative_error_bound_us"] + w["relative_error_bound_us"],
            line + "_interval_drift",
        )

    # Compare the END of a single observed zero-valued reply to the
    # independent enable indication. A response lacks a register identifier.
    stops = {t: stop for t, stop, d, _, _ in wire.packets(serial) if d == "rx"}
    axes = {}
    for sid, channel in e["axes"].items():
        reply = w["axes"][sid]
        item = {
            "reply": reply["observation"],
            "enable": channel["state"],
            "order": "unknown",
        }
        if (
            rx_present
            and reply["observation"] == "single_zero"
            and channel["state"] == "fell"
            and not w["problems"]
        ):
            rx = stops[reply["replies"][0][0]] - start
            delta = channel["last_change_us"] - rx
            item["fall_minus_reply_end_us"] = [delta - error, delta + error]
            item["order"] = (
                "after"
                if delta > error
                else "before"
                if delta < -error
                else "uncertain"
            )
        axes[sid] = item
    return {
        "capture": w["capture"],
        "source": w["kind"],
        "epoch": w["epoch"],
        "window_seq": w["window_seq"],
        **signals,
        "reply_rx_checked": rx_present,
        "max_absolute_residual_us": max(map(abs, residuals)),
        "combined_error_us": error,
        "uart_problems": w["problems"],
        "axes": axes,
        "support_high_throughout": e["support_high_throughout"],
        "all_fell_and_low_3s": e["all_fell_and_low_3s"],
        "low_tail": e["joint"],
        "progress": e["progress"],
        "tx_timing_compatible": True,
    }


def review(uart, raw, meta, manifest):
    report = {
        "scope": "time_compatibility_only",
        "same_episode_verified": False,
        "tx_timing_compatible": False,
        "independent_stop_verified": False,
        "hardware_clearance": False,
        "physical_release_verified": False,
        "request_ownership": "unknown",
    }
    try:
        report.update(_check(uart, raw, meta, manifest))
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        report["invalid"] = (
            str(exc) if isinstance(exc, ValueError) else "incomplete_record"
        )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("wire", "csv", "metadata", "manifest"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    result = review(
        args.wire.read_bytes(),
        args.csv.read_bytes(),
        args.metadata.read_bytes(),
        json.loads(args.manifest.read_bytes()),
    )
    print(json.dumps(result, indent=2))
    raise SystemExit(int("invalid" in result))
