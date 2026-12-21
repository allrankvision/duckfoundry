"""Run the staged ring with the archived supervisor on a synthetic 30-minute clock."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

import m2_incident_reader as ring
import m2_incident_trace as trace

DRIVER = r"""
int main() {
    for (unsigned scenario=0; scenario<10; ++scenario) {
        m2incident::Log incident;
        m2link::Probe linkProbe;
        const uint32_t at=157155, end=183000;
        // Counter wrap falls in the retained window at the target sequence.
        uint32_t command=0, base=0u-(at-3000u)*10000u;
        for (uint32_t seq=3000;seq<=end;++seq) {
            const uint32_t start=base+(seq-3000u)*10000u, pickedUs=start+30;
            const uint32_t offBegin=start+50, offEnd=start+190;
            const uint32_t sampleUs=start+3300, adoptedAt=start+3400;
            const bool got=seq%2==0;
            const bool extra=got && seq==at+1 && scenario==2;
            const uint32_t receivedBatch=got ? (extra ? 2u:1u):0u;
            if (got) command += extra || (seq==at+1 && scenario==5) ? 2 : 1;
            uint32_t age=20000;
            // Approach the limit without introducing a second fault on the
            // prior sample. Scenario 8 tests a reversed timestamp on its own.
            if (seq==at-3 && (scenario==3 || scenario==9)) age=36000;
            if (seq==at-1 && scenario==8) age=55000;
            if (seq==at-1 && scenario==3) age=55000; // old exactly 75ms at replacement
            if (seq==at-1 && scenario==4) age=75000; // new exactly 75ms
            if (seq==at-1 && scenario==9) age=54999; // old exactly 74999us
            struct {uint32_t seq,sourceUs;} cmd{command,adoptedAt-age};
            const uint32_t commandRxUs=got ? start-4000:0;
            const uint32_t reconnects=2, registeredSession=11;
            const bool continuous=true;
            struct {uint32_t seq;} s{seq};
            // PRIOR
            linkProbe.sample({seq,adoptedAt,sampleUs,sampleUs,10000,3400,
                              true,true,false,got,got?command:0,got?cmd.sourceUs:0,
                              commandRxUs,0,0,0,0});
            // PUSH
            if (seq==at && scenario==1) incident.reject(seq);
            if (scenario==1 && seq==at+3) incident.reject(seq);
            if (scenario==6 && seq==end-2) incident.reject(seq);
            if (scenario==7 && seq==end) incident.reject(seq-1); // final report arrives late

            if (!incident.done) assert(!incident.read(0,end));
        }
        assert(linkProbe.sealed && linkProbe.m[m2link::Ticks]==180001);
        assert(incident.done && incident.count==40);
        printf("%u %u %u %u %u",scenario,base-10000,linkProbe.m[m2link::FirstTick],
               linkProbe.m[m2link::FirstBits],uint32_t(incident.refused));
        const uint32_t n=m2incident::Header+incident.count*m2incident::Width;
        for(uint32_t i=0;i<n;++i) printf(" %u",incident.read(i,end));
        assert(incident.read(n,end)==0 && incident.read(UINT32_MAX,end)==0);
        printf("\n");
    }
}
"""


def generated(sketch):
    ino = (sketch / "sketch.ino").read_text()
    session = (sketch / "measured_seat_session.h").read_text()
    probe = session[
        session.index("namespace m2link {") : session.index("} // namespace m2link") + 1
    ]
    prior = ino[
        ino.index("      const uint32_t prior=linkProbe") : ino.index(
            "      linkProbe.sample("
        )
    ]
    push = ino[
        ino.index("      incident.push(") : ino.index("      if (linkProbe.sealed)")
    ]
    return (
        """#include <cassert>
#include <cstdio>
using atomic_t=int;
#define ATOMIC_INIT(x) (x)
template<class T> T atomic_get(const T *p){return *p;}
void atomic_set(int *p,int n){*p=n;}
#include "m2_incident_trace.h"
"""
        + probe
        + DRIVER.replace("// PRIOR", prior).replace("// PUSH", push)
    )


def verify(source, output):
    if not __debug__:
        raise RuntimeError("assertions required")
    output.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory() as d:
        sketch = Path(d) / "sketch"
        trace.stage(source, sketch)
        path = Path(d) / "verify"
        subprocess.run(
            [
                os.environ.get("CXX", "clang++"),
                "-std=c++17",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O2",
                "-fsanitize=address,undefined",
                "-fno-sanitize-recover=all",
                "-I",
                sketch,
                "-x",
                "c++",
                "-",
                "-o",
                path,
            ],
            input=generated(sketch),
            text=True,
            check=True,
        )
        raw = subprocess.check_output([path], text=True, timeout=15)
    (output / "raw.txt").write_text(raw)
    expected = [
        (0, 0),
        (157156, 1),
        (157156, 18),
        (157156, 4),
        (157154, 40),
        (157156, 16),
        (182999, 1),
        (0, 0),
        (157154, 32),
        (0, 0),
    ]
    for i, (line, expected_event) in enumerate(
        zip(raw.splitlines(), expected, strict=True)
    ):
        scenario, bound, first, bits, rejected, *words = map(int, line.split())
        attempts = [{"channel": 0, "seq": rejected, "reason": 3}] if rejected else []
        marker = [0] * 5 + [11, 2, bound]
        info = ring.decode(words, marker, attempts, {})
        rows = info["rows"]
        assert i == scenario and (info["trigger"], info["cause"]) == expected_event
        assert (first, bits) == {
            2: (157156, 256),
            3: (157156, 4),
            4: (157154, 520),
            5: (157156, 256),
            8: (157154, 512),
        }.get(i, (0, 0))
        assert len(rows) == 40 and info["final_tick"] == 183000
        assert rows[-1].seq == (
            min(info["trigger"] + 12, 183000) if info["trigger"] else 183000
        )
        assert not info["eligible_for_acceptance"]
        print(
            i,
            first,
            bits,
            rejected,
            info["trigger"],
            info["cause"],
            rows[0].seq,
            rows[-1].seq,
        )
    return raw


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    verify(args.source, args.output)
