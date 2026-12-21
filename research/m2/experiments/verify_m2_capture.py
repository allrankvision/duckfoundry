"""Compile the DISARM tag callbacks and transport against the private in-memory link."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

import m2_capture_trace as trace
import m2_page_trace as pages
import verify_m2_window as window

MAIN = r"""
int main(int argc,char** argv) {
    assert(argc==2);
    Fixture f(std::stoul(argv[1]));
    assert(f.transport.baudRate()==std::stoul(argv[1]));
    assert(f.peer.baudRate()==f.transport.baudRate());
    Bytes token(16,0);
    using namespace m2capture;
    assert(!bindCapture({1}));
    assert(!bindCapture(token));
    token[0]=0x11; token[15]=0x22;
    bridgeReady=false;
    assert(!bindCapture(token));
    bridgeReady=true;
    assert(bindCapture(token)==Magic);
    assert(!bindCapture(token));
    assert(!readCapture(Offset));
    capture.close(2999);
    assert(!bindCapture(token));
    Capture late;
    late.close(2999);
    assert(!late.bind(token.data(),16,0,0,1));

    f.conflict(&f.bridge.write_mutex);
    f.conflict(transportMutex);
    assert(f.send(0,262));
    assert(f.send(6,263,false,0,true));
    assert(!f.send(0,262));
    f.finish();
    assert(!readCapture(Offset));
    linkFrozen=1;
    assert(!readCapture(Offset));
    detailFrozen=1;
    assert(readCapture(Offset)==Magic && readCapture(Offset+1)==17 &&
           readCapture(Offset+4)==0x22000000u && readCapture(Offset+8)==2999);
    assert(readCapture(Offset+9)>2 && readCapture(Offset+10)==f.transport.baudRate());
    assert(readCapture(Offset+10)==readCapture(Offset+11));
    assert(!readCapture(Offset+12) && !readCapture(Offset+13));
    assert(!readCapture(Offset+Width) && !readCapture(UINT32_MAX));
    assert(readCapture(277)==m2window::Magic);
    unsigned locked=0;
    for(unsigned j=0;j<readCapture(282);j++) {
        unsigned reason=readCapture(277+8+18*j+1)>>16;
        if(reason==1 || reason==2) ++locked;
    }
    assert(locked>0 && locked+readCapture(Offset+9)==readCapture(280));
    printf("%u %u %u\n",readCapture(Offset+10),readCapture(Offset+9),locked);
    registeredSession=1;
    assert(!readCapture(Offset));
    registeredSession=0; bridgeReconnects=1;
    assert(!readCapture(Offset));
    bridgeReconnects=0; bridgeReady=false;
    assert(!readCapture(Offset));
    Capture reset;
    assert(!reset.read(0,0,0,rates()));
    Rates changed;
    changed.observe(115200,true);
    changed.observe(1000000,true);
    changed.observe(115200,false);
    assert(changed.first==changed.last && changed.changes==2 && changed.invalid==1);
}
"""


def run(source, *, paged=False):
    if not __debug__:
        raise RuntimeError("assertions required")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sketch = root / "sketch"
        (pages if paged else trace).stage(source, sketch)
        lib = sketch / window.LIB
        for name in (
            "Arduino.h",
            "Arduino_RPClite.h",
            "zephyr/kernel.h",
            "zephyr/sys/atomic.h",
        ):
            path = root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        replace = trace.consume.replace
        platform = replace(
            (window.NATIVE / "platform.h").read_text(),
            "    assert(timeout==1);",
            "    if(!timeout) return m->real.try_lock() ? 0 : -1;\n    assert(timeout==1);",
        )
        (root / "platform.h").write_text(platform)
        (root / "extracted.h").write_text(window.extract(sketch))
        stub = (window.NATIVE / "native.cpp").read_text().split("int main(", 1)[0]
        stub = replace(stub, "Fixture(){", "explicit Fixture(unsigned rate){")
        stub = replace(
            stub,
            "transport.begin(115200,115200);",
            """transport.begin(115200,2000000);
        peer.setBaudRates([](void*,uint32_t){},115200,seriallink::baudRateMask(115200,rate));""",
        )
        stub = replace(stub, "        run(20);", "        run(200);")
        ino = (sketch / "sketch.ino").read_text()
        handlers = ino[
            ino.index("static_assert(m2capture::Offset") : ino.index(
                "static void receiveCommand("
            )
        ]
        main = MAIN
        if paged:
            handlers += (window.NATIVE / "page_checks.h").read_text()
            main = replace(
                MAIN,
                "    registeredSession=1;",
                "    checkPages(token);\n    registeredSession=1;",
            )
        unit = root / "capture.cpp"
        unit.write_text(
            stub
            + """
k_mutex commandMu;
atomic_t registeredSession{0},bridgeReconnects{0};
"""
            + handlers
            + main
        )
        out = root / "check"
        subprocess.run(
            [
                os.environ.get("CXX", "clang++"),
                "-std=c++17",
                "-O2",
                "-pthread",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-I",
                lib,
                "-I",
                sketch,
                "-I",
                root,
                unit,
                *sorted((lib / "seriallink").glob("*.cpp")),
                "-o",
                out,
            ],
            check=True,
        )
        rows = []
        for rate in (115200, 1000000, 2000000):
            line = subprocess.check_output([out, str(rate)], text=True, timeout=10)
            actual, held, missed = map(int, line.split())
            assert actual == rate
            rows.append({"link_baud": actual, "sampled": held, "lock_failed": missed})
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--pages", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args.source, paged=args.pages), indent=2))
