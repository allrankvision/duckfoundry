"""Offline M2C2 regression from whole simulated M2H2+M2C1 windows.

Shift only the tick labels by an even offset. Preserve sample stamps,
host send times, dispatch intervals, batch counts and lock order.
"""
import csv
import json
from pathlib import Path
import subprocess
import tempfile

import m2_slot_reader as reader
import m2_slot_window
from test_m2_cycle_budget import BASE

proof, host, require = reader.proof, reader.early.host, reader.require
SHIFT = 2900
DRIVER = r"""
#include "m2_slot_window.h"
#include <cstdio>
#include <cassert>
int main() {
    m2slot::Trace log;
    unsigned n, origin, sid, links;
    assert(scanf("%u%u%u%u",&n,&origin,&sid,&links)==4);
    auto pick=[&](unsigned t,unsigned a,bool frozen){
        log.pick(t,a,a,0,false,0,0,sid,links,frozen);
    };
    for(unsigned t=2999;t<5900;t++)pick(t,origin-(5900-t)*10000u,false);
    for(unsigned i=0;i<n;++i){
        unsigned tick,begin,at,id,src,batch;
        assert(scanf("%u%u%u%u%u%u",&tick,&begin,&at,&id,&src,&batch)==6);
        if(!tick)log.write(id,src,begin,at,sid,links);
        else log.pick(tick,begin,at,batch,batch!=0,id,src,sid,links,false);
    }
    pick(5964,0,true);
    const uint8_t boot[]={1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16};
    const auto words=m2slot::Header+m2slot::Width*log.read(3,boot,5963);
    for(unsigned i=0;i<words;i++)printf("%u ",log.read(i,boot,5963));
}
"""


def shift(raw):
    events = host.decode(raw)
    out = bytearray(raw)
    for i, row in enumerate(events):
        if row.source:
            host.ROW.pack_into(out, host.HEAD.size+i*host.ROW.size,
                               *row._replace(source=row.source+SHIFT))
    return bytes(out)


def replay(exe, folder):
    data = json.loads((folder / "read.json").read_bytes())
    files = proof.stream.capture_files(folder, data)
    proof.router.pair.simulation(files, data)
    raw = files["host.bin"]
    words = json.loads(files["blocks.json"])[2]
    reference = proof.assess(raw, words)
    m = reader.early.decode(words)
    writes = {r.event: r for r in m["writes"]}
    links = next(iter(writes.values())).reconnects
    events = sorted(m["writes"]+m["takes"], key=lambda r: r.event)
    lines = [(len(events), m["takes"][0].start_us, m["session"], links)]
    for r in events:
        if isinstance(r, reader.early.Write):
            lines.append((0, r.entry_us, r.rx_us, r.seq, r.source_us, 0))
        else:
            src = writes[r.selected].source_us if r.selected else 0
            lines.append((r.tick+SHIFT, r.start_us, r.take_us, r.accepted, src, r.batch))
    body = "\n".join(" ".join(map(str, row)) for row in lines)
    received = subprocess.check_output([exe], input=body.encode(), timeout=4)
    page = list(map(int, received.split()))
    result = reader.review(page, shift(raw), boot=bytes(range(1, 17)),
                           session=m["session"], reconnects=links, final=5963)
    def key(report, offset):
        return [(v["tick"]-offset, v["selected"], v["skipped"], v["finding"])
                for v in report["jumps"]]
    require(reference["status"] == "checked" and key(reference, 0) == key(result, SHIFT),
            "different gap classification")
    require(len(result["overwritten"]) == len(reference["overwritten"]), "different coverage")
    return dict(retained=result["picks"], trigger=result["trigger"], jumps=result["jumps"],
                overwritten=result["overwritten"], words=len(page))


def run():
    echo = proof.ROOT / "runs/m2-goal-p0echo-20261221"
    batch = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        sketch, exe = tmp/"sketch", tmp/"test"
        stamp, _ = m2_slot_window.stage(BASE, sketch)
        require(stamp.encode() == reader.STAMP, "M2C2 build input")
        subprocess.run(["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-I", sketch, "-x", "c++", "-", "-o", exe],
                       input=DRIVER.encode(), check=True)
        with (echo/"results.csv").open() as f:
            for row in csv.DictReader(f):
                trial = (proof.ROOT/row["trial"]).resolve()
                require(trial.is_relative_to(echo), "unexpected path")
                result = replay(exe, trial)
                require(len(result["overwritten"]) == int(row["overwritten"]), "echo count")
                batch[str(trial.relative_to(echo))] = result
    require(len(batch) == 24, "echo coverage")
    return dict(stamp=stamp, shift=SHIFT, hardware_clearance=False, trials=batch)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
