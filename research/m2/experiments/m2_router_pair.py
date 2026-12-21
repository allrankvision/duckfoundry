"""Read two optional Router snapshots and join them to frozen M2L1 evidence.

The caller supplies an uninterrupted capture, external startup and original
trial identity. Stats alone do not prove device identity or ACK timing.
No endpoint discovery, service changes, retry, or device commands.
"""

import csv
import io
import json
import re
import struct
import zipfile
from collections import defaultdict
from pathlib import Path

if __package__:
    from . import m2_capture_reader as capture
    from . import m2_link_reader as link
else:
    import m2_capture_reader as capture
    import m2_link_reader as link

require = link.require
COUNTERS = (
    "baud_rate_switches",
    "baud_rate_failures",
    "baud_rate_fallbacks",
    "rx_data_bytes",
    "tx_acked_bytes",
    "rx_data_frames",
    "tx_acked_frames",
)


def snapshot(sample):
    require(
        type(sample) is dict and sample.get("protocol") == "reliable",
        "reliable link required",
    )
    sessions = sample.get("sessions")
    require(type(sessions) is int and 0 < sessions < 2**63, "generation")
    pair = sample.get("m2_pair_v1")
    require(
        type(pair) is dict and set(pair) == {"mcu", "router", "rate", "run"},
        "missing proven pair",
    )
    require(
        type(pair["run"]) is str and re.fullmatch("[A-Z2-7]{26,128}", pair["run"]),
        "Router instance",
    )
    require(
        type(pair["rate"]) is int and pair["rate"] in (1000000, 2000000),
        "unsupported rate",
    )
    ids = tuple(link.checked([pair["mcu"], pair["router"]]))
    current = sample.get("current")
    require(
        type(current) is dict
        and all(
            type(current.get(k)) is int and 0 <= current[k] < 2**64 for k in COUNTERS
        ),
        "current counters",
    )
    counts = tuple(current[k] for k in COUNTERS)
    require(counts[:3] == (1, 0, 0), "ambiguous baud history")
    return (pair["run"], sessions, pair["rate"], ids), counts[3:]


def read(bridge):
    """One call on an already authorized channel, outside the control loop."""
    sample = bridge.call("$/serial/stats", timeout=0.2)
    snapshot(sample)
    return sample


def bracket(before, after):
    origin, start = snapshot(before)
    end, finish = snapshot(after)
    require(origin == end, "Router process, session, rate or pair changed")
    require(
        all(a < b for a, b in zip(start, finish, strict=True)),
        "stale or regressing snapshot",
    )
    return origin[2:]


def review_stopped(path, tag, boot, *, startup, before, after, preflight=None):
    """Re-read one immutable archive using IDs from outside the MCU receipt."""
    rate, ids = bracket(before, after)
    return frozen(
        Path(path).read_bytes(), tag, boot, startup, rate, ids, preflight=preflight
    )


def frozen(blob, tag, boot, startup, rate, ids, *, preflight=None):
    """Check both the MCU link IDs and the selected baud before any stats query."""
    # Select from the independently saved preflight, never the receipt.
    mode = "link"
    if preflight is not None:
        require(type(preflight) is bytes and len(preflight) == 212, "invalid startup record")
        try:
            for mode in ("query", "rx", "budget", "first", "slot"):
                reader = capture.readout.startup_query(mode)
                if preflight[40:104] == reader.STAMP:
                    break
            else:
                raise ValueError("unrecognized startup source")
        except ImportError as exc:
            raise ValueError("preflight reader unavailable in this bundle") from exc
        require(reader.identify(preflight) == startup, "different preflight startup")
    report = capture.review_stopped(
        io.BytesIO(blob),
        tag,
        boot,
        startup=startup,
        segment_links=ids,
        with_stages=mode,
        preflight=preflight,
        require_observation=True,
    )
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        marker = json.loads(z.read("receipt.json"))["voltage"]["blocks"][3]
    require(marker[10] == rate, "different MCU baud")
    return report


def simulation(files, data, *, compare_echo=False):
    if __package__:
        from . import m2_handshake as handshake
        from . import m2_stream_review as stream
    else:
        import m2_handshake as handshake
        import m2_stream_review as stream
    rate, ids = bracket(*(json.loads(files[k + ".json"]) for k in ("before", "after")))
    require(
        rate == data["rate"]
        and ids == handshake.pair(files["pace.log"].decode(), rate),
        "different wire pair",
    )
    receipt = json.loads(files["joint.json"])
    blocks = json.loads(files["blocks.json"])
    stream.check_capture(files["board.bin"], blocks, receipt, files["host.bin"], rate)
    require(
        stream.consume.correlate(files["host.bin"], blocks[2]) == receipt["join"],
        "different command join",
    )
    tag = bytes.fromhex(receipt["tag"])
    startup = stream.verify_startup(files["startup.bin"], files["binding.bin"], tag)
    rt, raw, _, marker = blocks
    seg = files["board.bin.segments"]
    require(len(seg) % 4 == 0 and len(files["board.bin.link"]) == 40, "page length")
    rows = capture.decode_segments(
        struct.unpack(f"<{len(seg) // 4}I", seg), raw, rt, marker, tag, startup, ids
    )
    evidence = link.decode(
        struct.unpack("<10I", files["board.bin.link"]),
        marker,
        startup=startup,
        link_ids=ids,
    )
    events = defaultdict(list)
    for kind, *fields in csv.reader(files["mcu.csv"].decode().splitlines()):
        events[kind].append(tuple(map(int, fields)))
    full = set()
    if (
        any(k in data for k in ("tail_callbacks", "full_tail", "tail_policy"))
        or any(k in events for k in ("tail", "full_tail", "no_open_tail"))
    ):
        require("tail" in events and "tail_callbacks" in data, "missing tail trace")
        frames, _ = stream.pair_frames(files["pace.log"].decode().splitlines())
        full = stream.full_tail_attempts(events, data, frames)
    groups = stream.match_attempts(events, blocks, data["method"], full_tail=full)
    main = [groups[seq, 0] for seq in range(3000, 3064)]
    timing = {}
    if data.get("router_timing"):
        if __package__:
            from . import m2_router_timing
        else:
            import m2_router_timing
        timing = m2_router_timing.simulation(files, data, rows)
    echo = {}
    if "dispatch_lead" in data or "dispatch_lead" in events:
        require(data.get("decode_trace"), "lead without decode trace")
    if data.get("decode_trace"):
        if __package__:
            from . import m2_decode_fixture
            from . import m2_host_timing as host
        else:
            import m2_decode_fixture
            import m2_host_timing as host
        sent = [r for r in host.decode(files["host.bin"]) if r.outcome == host.SENT]
        echo.update(m2_decode_fixture.review_lead(data, events, sent))
        paths = m2_decode_fixture.inspect(
            files["mcu.csv.decode"], events["rx"], stream.consume.decode(blocks[2]),
            receipt["join"]["matched"],
        )
        for phase in ("taken", "waiting", "not_ready"):
            echo["decode_" + phase] = sum(r["phase"] == phase for r in paths)
    if "tail_callbacks" in data or "tail" in events:
        echo.update(stream.review_tails(events, data, files["pace.log"].decode()))
        if "tail_policy" in data:
            echo["tail_policy"] = data["tail_policy"]
            echo["pause_report"] = data["pause_report"]
        echo["full_appends"] = len(full)
        echo["full_window_appends"] = sum(3000 <= a.seq <= 3063 for a in full)
    if "diagnostic_slot" in data or "phase" in events or "pause_report" in data:
        require(
            data.get("trigger_seq") in (3032, 3033)
            and data.get("router_history") is True
            and data.get("method") == "duck_state",
            "diagnostic fixture",
        )
        echo.update(
            stream.diagnostic_phase(
                events,
                groups,
                data.get("diagnostic_slot"),
                data["aux"],
                trigger=data["trigger_seq"],
                pause_report=data.get("pause_report", 150),
            )
        )
        echo.update(stream.tail_timing(files, data, events, groups, echo["diag_tick"]))
        echo.update(
            stream.diagnostic_followup(
                stream.host.decode(files["host.bin"]),
                receipt["join"]["matched"],
                data["trigger_seq"] + 1,
                echo["next_sent"],
            )
        )
    if compare_echo or "echo_gate" in data or "diagnostic_slot" in data:
        if __package__:
            from . import m2_echo_review
        else:
            import m2_echo_review
        echo.update(
            m2_echo_review.measure(files, data, events, receipt["join"]["matched"])
        )
    if (set(events).intersection({"pair_policy", "pair_split", "last_wait", "last_wait_calls"})
            or set(data).intersection({"pair_policy", "pair_callbacks", "last_wait_us"})):
        if __package__:
            from . import m2_pair_cycle
        else:
            import m2_pair_cycle
        require(data.get("decode_trace") is True, "pair decode trace required")
        echo.update(m2_pair_cycle.inspect(files, data, events, groups, receipt["join"]["matched"], paths))
    return {
        **echo,
        **timing,
        "rate": rate,
        "case": data["case"],
        "lost": sum(bool(g[-1].reason) for g in main),
        "segment_rows": len(rows),
        "mcu_lock_samples": evidence["lock_samples"],
        "router_pair_matches": True,
        "hardware_clearance": False,
    }
