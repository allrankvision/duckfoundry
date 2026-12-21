"""Offline A/B test of the real transport, bridge gate and report loop.

Run from this directory with an archived DISARM sketch and an unused output path.
The native doubles do not open a port or emulate real MCU/Zephyr execution time.
"""

import argparse
import json
import os
import statistics
import subprocess
import tempfile
from pathlib import Path
from threading import Event, Lock
from types import SimpleNamespace

from m2_window_reader import OFFSET, collect_idle, read_frozen
from m2_window_trace import LIB, read_source, stage

NATIVE = Path(__file__).with_name("window_trace")
CASES = (
    "channels",
    "no_poll",
    "held",
    "nak",
    "unread",
    "newer",
    "recovery",
    "powered_flag",
    "bridge_lock",
    "transport_lock",
    "aux",
    "mismatch",
    "link_down",
    "main_3399",
    "main_3400",
    "bulk_4199",
    "bulk_4200",
    "full",
    "credit_stale",
    "capacity",
    "overflow",
)


def extract(sketch):
    lib = sketch / LIB
    bridge = (lib / "bridge.h").read_text()
    method = bridge[bridge.index("    bool tryNotify(") :]
    method = method[: method.index("\n    }") + 6]
    header = (sketch / "measured_seat_session.h").read_text()
    words = header[
        header.index("namespace m2rt {") : header.index(
            "static uint32_t readLocalResult"
        )
    ]
    reader = header[header.index("static uint32_t readLocalResult") :]
    reader = reader[: reader.index("\n}") + 2]
    ino = (sketch / "sketch.ino").read_text()
    body = ino[ino.index("    auto rtSend=") : ino.index("    bool accepted=rtSend(")]
    assert body.count("Bridge.tryNotify") == 1
    return (
        """
namespace m2link {constexpr uint32_t Count=49;}
namespace m2drops {constexpr uint32_t Count=86;}
struct {uint32_t m[86]{};} dropDetail,linkProbe;
atomic_t linkFrozen{0},detailFrozen{0};
struct NativeBridge{
    SerialLinkTransport* link_transport;
    k_mutex write_mutex;
    SerialLinkTransport* getLinkTransport(){return link_transport;}
"""
        + method
        + """
};
"""
        + words
        + reader
        + """
bool deliver(NativeBridge& Bridge,uint32_t bootReportSeq,unsigned ch,const Bytes& bytes,
             bool poweredSnapshot,uint32_t rtFrameUs,uint32_t reportSession) {
    struct {uint32_t failures[5]{},attempted=0,recovered=0;} delivery;
    uint8_t reason=0;

"""
        + body
        + """
    return rtSend(ch,"simulated",bytes);
}
"""
    )


def build(sketch, root, traced, *, retry_trace=False, board_gates=False):
    root.mkdir()
    for header in [
        "Arduino.h",
        "Arduino_RPClite.h",
        "zephyr/kernel.h",
        "zephyr/sys/atomic.h",
    ]:
        path = root / header
        path.parent.mkdir(exist_ok=True, parents=True)
        path.touch()
    source = extract(sketch)
    if board_gates:
        import m2_retry_board as board

        source = board.DECLARE + board.patch_send(source)
    if retry_trace:
        from m2_retry_trace import instrument

        source = '#include "../m2_stream_tools/retry.h"\n' + instrument(source)
    (root / "extracted.h").write_text(source)
    lib = sketch / LIB
    exe = root / "native"
    opts = ["-DM2_WINDOW"] if traced else []
    subprocess.run(
        [
            os.environ.get("CXX", "c++"),
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            "-pthread",
            "-I",
            lib,
            "-I",
            root,
            *opts,
            *(["-DM2_BOARD_GATES", "-I", sketch] if board_gates else []),
            *(["-DM2_RETRY_TRACE", "-I", NATIVE] if retry_trace else []),
            NATIVE / "native.cpp",
            *sorted((lib / "seriallink").glob("*.cpp")),
            "-o",
            exe,
        ],
        check=True,
    )
    return exe


def read_run(exe, case):
    raw = subprocess.check_output([exe, case], text=True, timeout=10)
    return [list(map(int, line.split(","))) for line in raw.splitlines()]


def validate(case, rt, words):
    if case == "mismatch":
        assert words[3:6] == [1, 1, 1] and words[9] == 0x040100
        assert words[10] == 1 and words[13] == 0 and words[15] & 65535 == 1024
        try:
            read_frozen(lambda i: words[i - OFFSET], rt)
        except ValueError as exc:
            assert "session" in str(exc)
            return {"session_changed": True}
        raise AssertionError("cross-session trace accepted")
    if case == "overflow":
        assert words[5:8] == [96, 8, 3025]
        try:
            read_frozen(lambda i: words[i - OFFSET], rt)
        except ValueError as exc:
            assert "overflow" in str(exc)
            return {"incomplete": True}
        raise AssertionError("overflow accepted")
    result = read_frozen(lambda i: words[i - OFFSET], rt)

    def fake_call(name, index, timeout):
        assert name == "duck_m2_read" and timeout == 0.2
        return rt[index - 135] if index < OFFSET else words[index - OFFSET]

    ctrl = SimpleNamespace(
        lock=Lock(),
        stop_event=Event(),
        mode="shadow",
        arm_pending=False,
        rx_time=1.0,
        feedback=SimpleNamespace(seq=183350, enabled=False),
        bridge=SimpleNamespace(call=fake_call),
    )
    assert collect_idle(ctrl, lambda: 1.0) == {
        "rt": rt,
        "words": words,
        "decoded": result,
    }
    rows = result["attempts"]
    if case in ("bridge_lock", "transport_lock"):
        assert len(rows) == 4
        assert all(
            r["snapshot"] is None and r["reason"] == (1 if case == "bridge_lock" else 2)
            for r in rows
        )
    if case == "capacity":
        assert len(rows) == 96
    if case in ("powered_flag", "newer", "link_down", "bulk_4200", "main_3400"):
        assert len(rows) == 1
    if case in ("bulk_4199", "main_3399"):
        assert len(rows) == 2
    if case.startswith("bulk_"):
        assert rows[0]["seq"] == 3000 and rows[0]["channel"] == 6
    if case == "recovery":
        assert len(rows) == 2 and rows[-1]["reason"] == 0
        assert rows[0]["snapshot"]["writable"] == 0
        last = rows[-1]["snapshot"]
        assert (last["acknowledged"], last["credits"], last["writable"]) == (4, 2, 1024)
    expected = {
        "no_poll": (4, 0, 4, 0, 0),
        "held": (4, 4, 4, 0, 0),
        "nak": (4, 4, 4, 4, 0),
        "unread": (0, 0, 1, 0, 256),
        "full": (0, 0, 0, 0, 0),
        "credit_stale": (0, 0, 0, 0, 0),
    }
    if case in expected:
        assert len(rows) == 4
        for row in rows:
            assert (
                tuple(
                    row["snapshot"][name]
                    for name in ("queued", "sent", "credit", "retransmits", "writable")
                )
                == expected[case]
            )
    return result


def run(source):
    if not __debug__:
        raise RuntimeError("assertions required")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        read_source(source)
        stage(source, root / "staged")
        before = build(source, root / "before", False)
        after = build(root / "staged", root / "after", True)
        cases = {}
        for case in CASES:
            reference = read_run(before, case)
            measured = read_run(after, case)
            if reference != measured[:2]:
                raise AssertionError(
                    "changed payload, frames, retransmits, clock or M2Q1 in " + case
                )
            counts, rt, words = measured
            decoded = validate(case, rt, words)
            cases[case] = {
                "counts": counts,
                "rt": rt,
                "words": words,
                "decoded": decoded,
            }
            print(case, counts, words[:8], flush=True)
        # Host timings compare two versions within each run, not hardware limits.
        for mode, calls in [("bench_accept", 100), ("bench", 9000)]:
            times = {"before": [], "after": []}
            for round_no in range(6):
                pair = [("before", before), ("after", after)]
                for key, exe in pair if round_no % 2 == 0 else reversed(pair):
                    times[key].extend(x[0] / calls for x in read_run(exe, mode)[2:])
            for key, values in times.items():
                print(
                    mode,
                    key,
                    "median batch ns/call",
                    round(statistics.median(values), 2),
                    "p95",
                    round(sorted(values)[int(0.95 * len(values))], 2),
                )
            cases[mode] = times
        return cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = run(args.source)
    with args.output.open("x") as out:
        out.write(json.dumps(data, indent=2) + "\n")
