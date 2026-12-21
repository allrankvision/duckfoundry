"""Generate a pinned Router build overlay, never modify or install a service.

The candidate only adds an opt-in, local-only stats field. No per-frame
instrumentation. The separate fixture replaces serial I/O with an inherited
socketpair and disables the TCP monitor. Never deploy the fixture.
"""

import hashlib
import json
import sys
from pathlib import Path

PINS = {
    "main.go": "d80c61b0a44eb9c0a258abe8f84c2432ffb8e8948fee7f6e8b5a78f646badf4f",
    "internal/seriallink/link.go": "fd6a9740a2505cf355c59e0fe7306a1d75d3fe634f1e01a4e034f6a8a757017d",
}

SNAPSHOT = """
// M2Pair is scoped to one reliable session. Never add it to lifetime totals.
type M2Pair struct {
    MCU uint32 `msgpack:"mcu"`
    Router uint32 `msgpack:"router"`
    Rate int `msgpack:"rate"`
    Run string `msgpack:"run"`
}

func (l *Link) M2Snapshot(run string) (Stats, *M2Pair) {
    s := l.session
    s.mu.Lock()
    defer s.mu.Unlock()
    if run == "" || s.state != stateEstablished || !s.peerKnown ||
       !s.peerActive || s.baudPhase != baudFast || !s.baudProven ||
       s.baudTarget != s.baudRate {
        return s.stats, nil
    }
    return s.stats, &M2Pair{MCU:s.peer.nonce, Router:s.nonce, Rate:s.baudRate, Run:run}
}
"""


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(old)
    return text.replace(old, new)


def modify(text):
    text = replace(text, '"cmp"', '"cmp"\n "crypto/rand"')
    text = replace(
        text,
        "var stats serialStats",
        """var stats serialStats
        if cfg.ListenTCPAddr == "" && cfg.ListenUnixAddr != "" && os.Getenv("M2_LOCAL_LINK_STATS") == "1" {
            stats.m2Run = rand.Text()
        }""",
    )
    text = replace(
        text, "type serialStats struct {", "type serialStats struct {\n m2Run string"
    )
    text = replace(
        text,
        "type serialStatsResponse struct {",
        """type serialStatsResponse struct {
        Pair *seriallink.M2Pair `msgpack:"m2_pair_v1,omitempty"`""",
    )
    return replace(
        text,
        "res.Current = s.link.Stats()",
        "res.Current, res.Pair = s.link.M2Snapshot(s.m2Run)",
    )


def fixture(text):
    text = replace(text, '"github.com/arduino/arduino-router/internal/monitorapi"', "")
    text = replace(
        text, "monitorapi.Register(router, cfg.MonitorPortAddr)", "error(nil)"
    )
    text = replace(
        text,
        "serial.Open(cfg.SerialPortAddr, serialMode(cfg.SerialBaudRate))",
        "m2PrivatePort()",
    )
    return (
        text
        + """
type m2Socket struct { *os.File }
func (s m2Socket) Drain() error {return nil}
func (s m2Socket) SetMode(*serial.Mode) error {return nil}
func m2PrivatePort() (m2Socket,error) {return m2Socket{os.Stdin},nil}
"""
    )


def generate(src, out):
    out.mkdir()
    files = {}
    for name, digest in PINS.items():
        path = (src / name).resolve()
        blob = path.read_bytes()
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError("different upstream file: " + name)
        files[name] = blob.decode()
    main = modify(files["main.go"])
    link = out / "link.go"
    link.write_text(files["internal/seriallink/link.go"] + SNAPSHOT)
    for name, body in (("candidate", main), ("fixture", fixture(main))):
        path = out / (name + ".go")
        path.write_text(body)
        mapping = {
            str((src / "main.go").resolve()): str(path.resolve()),
            str((src / "internal/seriallink/link.go").resolve()): str(link.resolve()),
        }
        (out / (name + ".json")).write_text(json.dumps({"Replace": mapping}))

    mapping = json.loads((out / "candidate.json").read_text())
    mapping["Replace"][str((src / "internal/seriallink/m2pair_test.go").resolve())] = (
        str(Path(__file__).with_name("pair_test.go.in").resolve())
    )
    (out / "test.json").write_text(json.dumps(mapping))


if __name__ == "__main__":
    generate(Path(sys.argv[1]), Path(sys.argv[2]))
