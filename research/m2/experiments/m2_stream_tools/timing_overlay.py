"""Optional, bounded per-session evidence for the pinned Router pair candidate."""

import json
import sys
from pathlib import Path

import pair_overlay
from pair_overlay import replace


def generate(src, out):
    pair_overlay.generate(src, out)
    path = out / "link.go"
    text = path.read_text()
    for old, new in [
        ("type Config struct {", "type Config struct {\n M2Timing, M2History bool"),
        ("type session struct {", "type session struct {\n m2 *m2Tape"),
        (
            "s.cond = sync.NewCond(&s.mu)",
            "if cfg.M2Timing {s.m2=&m2Tape{epoch:now}; if cfg.M2History {s.m2.history=make([]m2Compact,m2HistoryCapacity)}}\n s.cond = sync.NewCond(&s.mu)",
        ),
        (
            "s.stats.RxDataFrames++",
            "s.stats.RxDataFrames++\n if s.m2!=nil {s.m2.accept(s.stats.RxDataFrames,len(f.payload))}",
        ),
        (
            "f.ack = s.expected",
            "f.ack = s.expected\n if s.m2!=nil {s.m2.prepare(s.stats.RxDataFrames)}",
        ),
        (
            "_, err := l.port.Write(buf)",
            """var start,end uint64
        if t:=l.session.m2;t!=nil {start=t.now()}
        n,err := l.port.Write(buf)
        if t:=l.session.m2;t!=nil {end=t.now()}""",
        ),
        (
            "l.session.FrameSent(f, err)",
            "l.session.FrameSent(f,err,start,end,n==len(buf))",
        ),
        (
            "func (s *session) FrameSent(f frame, err error) {",
            "func (s *session) FrameSent(f frame, err error,start,end uint64,full bool) {",
        ),
        (
            "s.stats.TxFrames++",
            "if s.m2!=nil {s.m2.sent(f,start,end,full)}\n s.stats.TxFrames++",
        ),
        (
            '    if run == "" ||',
            """    return s.m2PairLocked(run)
}
func (s *session) m2PairLocked(run string) (Stats,*M2Pair) {
    if run == "" ||""",
        ),
    ]:
        text = replace(text, old, new)
    path.write_text(
        text
        + Path(__file__)
        .with_name("router_timing.go.in")
        .read_text()
        .split("package seriallink", 1)[1]
    )
    for name in ("candidate", "fixture"):
        path = out / (name + ".go")
        text = path.read_text()
        text = replace(
            text,
            'err = router.RegisterMethod("$/serial/stats",',
            'timing := stats.m2Run!="" && os.Getenv("M2_LOCAL_ACK_TIMING")=="1"; history:=timing && os.Getenv("M2_LOCAL_ACK_HISTORY")=="1"\n err = router.RegisterMethod("$/serial/stats",',
        )
        key = "if len(params) != 0 {"
        pos = text.index(
            key, text.index('err = router.RegisterMethod("$/serial/stats",')
        )
        text = text[:pos] + text[pos:].replace(
            key,
            """trace := timing && len(params)==1 && params[0]=="m2_ack_v1"
            var ids []uint64
            if history && len(params)==2 && params[0]=="m2_ack_v2" {
                if key,ok:=params[1].(string);ok && len(key)<=96*5*8 && len(key)%8==0 {
                    if packed,err:=hex.DecodeString(key);err==nil {
                        ids=make([]uint64,len(packed)/4)
                        for i:=range ids { ids[i]=uint64(binary.LittleEndian.Uint32(packed[4*i:])) }
                    }
                }
            }
            if !trace && ids==nil && len(params) != 0 {""",
            1,
        )
        text = replace(text, '"encoding/hex"', '"encoding/hex"\n "encoding/binary"')
        text = replace(text, "res(stats.get(), nil)", "res(stats.get(trace,ids),nil)")
        text = replace(
            text,
            "seriallink.New(port, seriallink.Config{",
            "seriallink.New(port, seriallink.Config{\n M2Timing:timing,M2History:history,",
        )
        text = replace(
            text,
            "type serialStatsResponse struct {",
            'type serialStatsResponse struct {\n Trace []byte `msgpack:"m2_ack_v1,omitempty"`\n History []byte `msgpack:"m2_ack_v2,omitempty"`',
        )
        text = replace(
            text,
            "func (s *serialStats) get()",
            "func (s *serialStats) get(trace bool,ids []uint64)",
        )
        text = replace(
            text,
            "res.Current, res.Pair = s.link.M2Snapshot(s.m2Run)",
            """if ids!=nil {
            res.Current,res.Pair,res.History=s.link.M2HistorySnapshot(s.m2Run,ids)
        } else if trace {
            res.Current,res.Pair,res.Trace=s.link.M2TimedSnapshot(s.m2Run)
        } else {res.Current, res.Pair = s.link.M2Snapshot(s.m2Run)}""",
        )
        path.write_text(text)
    # Only the socketpair fixture receives an artificial pause. Candidate
    # source and binary contain neither the hook nor the inherited pipe.
    fixture = out / "fixture_link.go"
    body = replace((out / "link.go").read_text(), '"fmt"', '"fmt"\n "syscall"\n "os"')
    body = replace(
        body,
        "var start,end uint64",
        "if f.typ==frameData || f.typ==frameAck {pauseWrite(f.ack)}\n var start,end uint64",
    )
    import ack_overlay

    pulse = ack_overlay.TRACE[
        ack_overlay.TRACE.index("var pulse") : ack_overlay.TRACE.index("type receipt")
    ]
    pulse = pulse.replace("before:=traceTime()", "").split("fmt.Fprintf")[0] + "}\n"
    fixture.write_text(body + "\n" + pulse)
    path = out / "fixture.json"
    obj = json.loads(path.read_text())
    obj["Replace"][str((src / "internal/seriallink/link.go").resolve())] = str(
        fixture.resolve()
    )
    path.write_text(json.dumps(obj))
    path = out / "test.json"
    obj = json.loads(path.read_text())
    obj["Replace"][str((src / "internal/seriallink/m2timing_test.go").resolve())] = str(
        Path(__file__).with_name("router_timing_test.go.in").resolve()
    )
    path.write_text(json.dumps(obj))


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
