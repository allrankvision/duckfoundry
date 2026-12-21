"""Instrument a temporary Go build without editing the archived router."""

import hashlib
import json
import sys
from pathlib import Path

PIN = "fd6a9740a2505cf355c59e0fe7306a1d75d3fe634f1e01a4e034f6a8a757017d"

# One session. Receiver and sender each own one array. Close waits for both.
TRACE = r"""
var traceEpoch = time.Now()
var pulse = os.Getenv("M2_PRIVATE_ACK_PULSE")
var lastAck uint8
func pauseWrite(ack uint8) {
    changed := ack != lastAck
    lastAck = ack
    if pulse=="" || !changed { return }
    var fd, ms int
    n, err := fmt.Sscanf(pulse,"%d,%d",&fd,&ms)
    if n!=2 || err!=nil || fd<3 || ms<1 || ms>150 { panic("invalid pulse") }
    var b [1]byte
    n, err = syscall.Read(fd,b[:])
    if err==syscall.EAGAIN || err==syscall.EINTR { return }
    if n!=1 || err!=nil || b[0]!='P' { panic("trigger") }
    pulse=""
    before:=traceTime()
    time.Sleep(time.Duration(ms)*time.Millisecond)
    fmt.Fprintf(os.Stderr,"ack_pause,%d,%d,%d\n",returns,before,traceTime())
}
type receipt struct { seq uint8; size int; at int64 }
type returnFrame struct {
    kind, seq, ack, credit uint8
    size int
    created, start, end int64
    complete bool
}
// Short, local fixture only. Keep the data off the timed logging path.
var recordShort = os.Getenv("M2_PRIVATE_SHORT")=="1"
var shortData [8192][64]byte
var accepted [8192]receipt
var sentBack [8192]returnFrame
var accepts, returns int
// readLoop owns the first three stamps. Receipt and drain share session.mu.
var portRead, decoded, locked int64
type ingress struct { read, decode, lock int64; buffered int }
var stages [8192]ingress
type consumption struct { at int64; received, size, left int }
var reads [65536]consumption
var drained int
var boardID,routerID uint32
func traceTime() int64 { return time.Since(traceEpoch).Nanoseconds() }
func dumpTrace() {
    fmt.Fprintf(os.Stderr,"linkids,%d,%d\n",boardID,routerID)
    fmt.Fprintf(os.Stderr, "ackcount,%d,%d\n", accepts, returns)
    for i,r := range accepted[:accepts] {
        if recordShort && r.size<=64 { fmt.Fprintf(os.Stderr,"shortdata,%d,%x\n",i+1,shortData[i][:r.size]) }
        fmt.Fprintf(os.Stderr,"accepted,%d,%d,%d\n",r.seq,r.size,r.at)
    }
    fmt.Fprintf(os.Stderr,"draincount,%d,%d\n",accepts,drained)
    for i,r := range stages[:accepts] {
        fmt.Fprintf(os.Stderr,"ingress,%d,%d,%d,%d,%d\n",i+1,r.read,r.decode,r.lock,r.buffered)
    }
    for i,r := range reads[:drained] {
        fmt.Fprintf(os.Stderr,"drain,%d,%d,%d,%d,%d\n",i+1,r.at,r.received,r.size,r.left)
    }
    for _,r := range sentBack[:returns] {
        fmt.Fprintf(os.Stderr,"returned,%d,%d,%d,%d,%d,%d,%d,%d,%t\n",
            r.kind,r.seq,r.ack,r.credit,r.size,r.created,r.start,r.end,r.complete)
    }
}
"""


def build(path, out):
    if hashlib.sha256(path.read_bytes()).hexdigest() != PIN:
        raise ValueError("unrecognized router")
    text = path.read_text()
    for old, new in (
        ('"log/slog"', '"log/slog"\n "os"\n "syscall"'),
        (
            "<-l.readerDone\n",
            "<-l.readerDone\n l.session.mu.Lock()\n defer l.session.mu.Unlock()\n dumpTrace()\n",
        ),
        (
            "n, err := l.port.Read(buf)",
            "n, err := l.port.Read(buf); portRead=traceTime()",
        ),
        (
            "func (s *session) Receive(f frame, err error) {\n\ts.mu.Lock()",
            """func (s *session) Receive(f frame, err error) {
            decoded=traceTime()
            s.mu.Lock()
            locked=traceTime()""",
        ),
        (
            "n, _ := s.recvBuf.Read(p)",
            """n, _ := s.recvBuf.Read(p)
            if n>0 {
                reads[drained]=consumption{traceTime(),accepts,n,s.recvBuf.Len()}
                drained++
            }""",
        ),
        (
            "s.expected++",
            """s.expected++
            if accepts==0 { boardID=s.peer.nonce; routerID=s.nonce }
            if boardID!=s.peer.nonce || routerID!=s.nonce { panic("new link") }
            accepted[accepts]=receipt{f.seq,len(f.payload),traceTime()}
            if recordShort && len(f.payload)<=64 { copy(shortData[accepts][:],f.payload) }
            stages[accepts]=ingress{portRead,decoded,locked,s.recvBuf.Len()}
            accepts++""",
        ),
        (
            "f.ack = s.expected",
            """f.ack = s.expected
            sentBack[returns].created = traceTime()""",
        ),
        (
            "_, err := l.port.Write(buf)",
            """if f.typ==frameAck || f.typ==frameData { pauseWrite(f.ack) }
        start := traceTime()
        n, err := l.port.Write(buf)
        if f.typ==frameAck || f.typ==frameData {
            sentBack[returns]=returnFrame{uint8(f.typ),f.seq,f.ack,f.wnd,len(f.payload),
                sentBack[returns].created,start,traceTime(),n==len(buf) && err==nil}
            returns++
        }""",
        ),
    ):
        if text.count(old) != 1:
            raise ValueError(old)
        text = text.replace(old, new)
    overlay = out / "trace.go"
    overlay.write_text(text + TRACE)
    (out / "overlay.json").write_text(
        json.dumps({"Replace": {str(path.resolve()): str(overlay.resolve())}})
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
