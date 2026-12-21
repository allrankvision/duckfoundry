"""Offline-only extension of the boot-bound DISARM diagnostic. No installation."""
import argparse
from pathlib import Path

from m2_window_trace import LIB, replace

HEADER = Path(__file__).with_suffix(".h")


def instrument(lib):
    (lib / HEADER.name).write_bytes(HEADER.read_bytes())
    path = lib / "seriallink_transport.h"
    text = '#include "m2_rx_cycle.h"\n' + path.read_text()
    for old, new in (
        ("        while (true) {\n            k_mutex_lock(&mutex, K_FOREVER);",
         """        while (true) {
            auto& rx=m2rx::trace();
            rx.begin(micros());
            k_mutex_lock(&mutex, K_FOREVER);
            rx.acquired(micros());
            uint32_t consumed=0;"""),
        ("buf[n++] = uint8_t(serial->read());",
         "buf[n++] = uint8_t(serial->read());\n                ++consumed;"),
        ("            k_condvar_broadcast(&cond);",
         "            rx.finish(micros(),consumed,session());\n            k_condvar_broadcast(&cond);"),
    ):
        text = replace(text, old, new)
    path.write_text(text)


def stage(source, output):
    import m2_startup_query as query
    import m2_restore_audit as audit
    import m2_runtime_stamp as stamp

    old, tree = query.stage(source, output)
    audit.require(old.encode() == query.STAMP and tree == audit.QUERY_TREE, "changed Q1")
    instrument(output / LIB)
    ino = output / "sketch.ino"
    s = replace(ino.read_text(), old, stamp.ZERO)
    key = "static m2refusal::Log refusalLog;"
    s = replace(s, key, key + """
static_assert(m2identity::Offset+m2identity::Words==m2rx::Offset);
static m2rx::Frozen<m2refusal::Depth> rxLog;""")
    key = "    if(i>=m2identity::Offset)"
    s = replace(s, key, """    if(i>=m2rx::Offset){
        if(!atomic_get(&m2boot::ready))return 0;
        auto meta=[](unsigned j){
            return refusalLog.read(j,m2boot::id,uint32_t(atomic_get(&incident.refused)),
                                   linkProbe.m[m2link::LastSeq]);
        };
        const auto pos=i-m2rx::Offset;
        return rxLog.read(pos,meta(1),pos<10 ? meta(pos) : 0);
    }
""" + key)
    key = "      if (linkProbe.sealed) atomic_set(&linkFrozen,1);"
    s = replace(s, key, """      if(refusalLog.last==s.seq)
        rxLog.ring[s.seq%m2refusal::Depth]=m2rx::trace().snapshot([]{return uint32_t(micros());});
""" + key)
    page = output / "m2_page_trace.h"
    key = "    } else if(start >= m2identity::Offset){"
    page.write_text(replace(page.read_text(), key, """    } else if(start >= m2rx::Offset){
        return start==m2rx::Offset && count==m2rx::Words && readCapture(start)==m2rx::Magic;
""" + key))
    ino.write_text(s)
    new = stamp.index(output)
    ino.write_text(replace(s, stamp.ZERO, new))
    return new, stamp.index(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    print(*stage(args.source, args.output))
