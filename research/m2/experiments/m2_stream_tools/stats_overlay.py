"""Use the archived Router's actual counter methods in the private relay."""

import hashlib
import json
import sys
from pathlib import Path

PIN = "d80c61b0a44eb9c0a258abe8f84c2432ffb8e8948fee7f6e8b5a78f646badf4f"

SAMPLE = r"""
    var stats serialStats
    stats.newSession("reliable",link)
    type observation struct { begin,end int64; sample serialStatsResponse }
    var samples [4096]observation
    count := 0
    sample := func(){
        begin := seriallink.TraceNS()
        value := stats.get()
        samples[count]=observation{begin,seriallink.TraceNS(),value}
        count++
    }
    sample()
    ticker := time.NewTicker(5*time.Millisecond)
    defer ticker.Stop()
    defer func(){
        report("statcount,%d",count)
        for i,r := range samples[:count] {
            v:=r.sample
            if v.Protocol!="reliable" { panic("wrong protocol") }
            report("snapshot,%d,%d,%d,%d,%d,%d,%d,%d",i,r.begin,r.end,v.Sessions,v.RxBytes,
                v.Current.RxDataBytes,v.Current.RxDataFrames,v.Total.RxDataBytes)
        }
    }()
"""


def generate(main, out):
    if hashlib.sha256(main.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected Router source")
    text = main.read_text()
    methods = text[text.index("// serialStats keeps") : text.index("func waitForPort(")]
    relay = Path(__file__).with_name("relay.go").resolve()
    code = relay.read_text()
    for old, new in (
        ('"fmt"', '"fmt"\n"io"\n"sync"\n"sync/atomic"'),
        ("var ended <-chan struct{}", SAMPLE + "var ended <-chan struct{}"),
        (
            "router.Accept(&delayedRead{Link: link, fd: fd, delay: time.Duration(ms) * time.Millisecond})",
            "router.Accept(stats.count(&delayedRead{Link: link, fd: fd, delay: time.Duration(ms) * time.Millisecond}))",
        ),
        ("router.Accept(link)", "router.Accept(stats.count(link))"),
        ("case <-tick.C:", "case <-ticker.C: sample()\n case <-tick.C:"),
    ):
        if code.count(old) != 1:
            raise ValueError(old)
        code = code.replace(old, new)
    dest = out / "sample.go"
    dest.write_text(code + "\n" + methods)
    with (out / "trace.go").open("a") as f:
        f.write("\nfunc TraceNS() int64 { return traceTime() }\n")
    overlay = out / "overlay.json"
    data = json.loads(overlay.read_text())
    data["Replace"][str(relay)] = str(dest.resolve())
    overlay.write_text(json.dumps(data))


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
