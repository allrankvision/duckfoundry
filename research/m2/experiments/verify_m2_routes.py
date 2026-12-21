"""Host comparison of two disposable DISARM copies. No real port or device."""

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

import m2_readout_trace as readout
import m2_route_trace as routes

HERE = Path(__file__).resolve().parent
DEPS = HERE.parent / ".tools/unoq-bench-build/data/internal"


def function(text, name):
    start = text.index("static " + name)
    return text[start : text.index("\n}", start) + 2] + "\n"


def build(
    directory,
    source,
    candidate,
    deps,
    *,
    driver=None,
    incident=False,
    pooled=False,
    ack_trace=False,
    segment_trace=False,
    share_tail=False,
    decode_trace=False,
):
    sketch = directory / "sketch"
    if pooled:
        import m2_pool_trace

        if not candidate or not incident:
            raise ValueError("pooled observer requires incident candidate")
        m2_pool_trace.stage(source, sketch)
    elif incident:
        import m2_incident_trace

        if not candidate:
            raise ValueError("incident observer requires route candidate")
        m2_incident_trace.stage(source, sketch)
    else:
        (routes if candidate else readout).stage(source, sketch)
    lib = sketch / routes.LIB
    if segment_trace:
        import m2_link_observe
        import m2_segment_board as segments

        segments.gates.patch_link(sketch)
        segments.extend(sketch)
        m2_link_observe.extend(sketch)
    if share_tail:
        import m2_tail_fixture

        if not segment_trace or not driver or driver.name != "m2_stream.cpp":
            raise ValueError("tail sharing requires offline stream driver")
        m2_tail_fixture.patch(lib, routes.replace)
        m2_tail_fixture.patch_transport(lib, routes.replace)
    if decode_trace:
        import m2_decode_fixture

        if not share_tail:
            raise ValueError("decode trace requires offline tail fixture")
        m2_decode_fixture.patch(lib, routes.replace)
    if ack_trace:
        link = lib / "seriallink/link.cpp"
        link.write_text(
            routes.replace(
                link.read_text(),
                "progress.ackMs = now;",
                """progress.ackMs = now;
            extern void traceAck(uint32_t, uint32_t);
            traceAck(progress.acknowledged, n);""",
            )
        )
    for sub in ["Arduino.h", "zephyr/kernel.h", "zephyr/sys/atomic.h"]:
        p = directory / sub
        p.parent.mkdir(exist_ok=True, parents=True)
        p.touch()
    # Expose only the simulated link and loop counters to the driver.
    for filename, mark in [
        ("bridge.h", "class BridgeClass {"),
        (
            "seriallink_transport.h",
            "class SerialLinkTransport final : public ITransport {",
        ),
    ]:
        p = lib / filename
        p.write_text(routes.replace(p.read_text(), mark, mark + "\npublic:"))
    s = (sketch / "sketch.ino").read_text()
    code = function(s, "bool bridgeSessionReady(") + function(s, "void receiveCommand(")
    if candidate:
        code += function(s, "void publishRoutes(")

    take = s[
        s.index("    bool got = pending") : s.index(
            "    if (seq+1u == m2consume::Start-1)"
        )
    ]
    code += (
        "bool consume() { CommandPacket cmd{}; uint32_t commandRxUs=0;\n"
        + take
        + "return got && cmd.seq==latest.seq && commandRxUs==latestCommandRxUs; }\n"
    )
    names = re.findall(r'^  provideRoute\("([^"]+)"', s, re.MULTILINE)
    if len(names) != 9 or names[0] != "duck_command" or names[4] != "duck_m2_page":
        raise RuntimeError("unexpected registered routes")
    (directory / "callbacks.inc").write_text(
        code
        + "static const char* names[]={"
        + ",".join('"' + x + '"' for x in names)
        + "};\n"
    )
    includes = [directory, sketch, lib, sketch / "libraries/Arduino_RPClite/src"]
    for name in ("ArxContainer", "ArxTypeTraits", "DebugLog", "MsgPack"):
        (path,) = deps.glob(f"{name}_*/{name}")
        includes.append(path)
    exe = directory / "native"
    subprocess.run(
        [
            os.environ.get("CXX", "clang++"),
            "-std=c++17",
            "-O1",
            "-fsanitize=address,undefined",
            "-fno-sanitize-recover=all",
            *(f"-I{path}" for path in includes),
            f"-DCANDIDATE={int(candidate)}",
            f"-DINCIDENT={int(incident)}",
            driver if driver is not None else HERE / "verify_m2_routes.cpp",
            *sorted((lib / "seriallink").glob("*.cpp")),
            "-o",
            exe,
        ],
        check=True,
    )
    return exe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--deps", type=Path, default=DEPS)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        for candidate in (False, True):
            root = Path(temp) / str(int(candidate))
            root.mkdir()
            exe = build(root, args.source, candidate, args.deps)
            cases = [
                "fast",
                "delay",
                "lost",
                "reject",
                "late",
                "backlog",
                "read_reset",
                "write_reset",
                "take_reset",
            ]
            cases += ["boot_ok", "boot_retry", "boot_drop", "boot_early", "boot_reject"]
            if candidate:
                cases += ["boot_stack_serial", "boot_stack_rpc"]
                cases += ["wrong_id", "every_lost", "refresh", "busy", "preempt"]
            for test in cases:
                subprocess.run([exe, test], timeout=8, check=True)


if __name__ == "__main__":
    main()
