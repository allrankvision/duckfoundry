"""Stage a separate offline M2Q1 DISARM variant."""

from m2_startup_reader import STAMP, decode, read

__all__ = ["STAMP", "decode", "read", "stage"]

QUERY = """    // This read has no access to binding, command or feedback state.
    if (request.size() == 20 && !memcmp(request.data(),"M2Q1",4)) {
        if (!atomic_get(&m2boot::ready) || !bridgeSessionReady() ||
            m2bus::failed() || !m2boot::varied(request.data()+4)) return {};
        Reply reply{};
        memcpy(reply.data(),request.data(),20);
        memcpy(reply.data()+20,m2QuerySource,64);
        memcpy(reply.data()+84,m2boot::id,16);
        return reply;
    }
"""


def stage(source, output):
    import m2_link_observe
    import m2_link_reader
    import m2_restore_audit as audit
    import m2_runtime_stamp as stamp
    from m2_window_trace import replace

    old, tree = m2_link_observe.stage(source, output)
    audit.require(
        old.encode() == m2_link_reader.STAMP and tree == audit.LINK_TREE, "changed L1"
    )
    page = output / "m2_page_trace.h"
    key = "    if (request.size() != Header) return {};"
    page.write_text(replace(page.read_text(), key, QUERY + key))
    ino = output / "sketch.ino"
    text = replace(
        ino.read_text(),
        f'  static constexpr char sourceId[] = "{old}";',
        "  constexpr auto& sourceId = m2QuerySource;",
    )
    key = "static std::array<uint8_t,100> bindCapture"
    text = replace(
        text, key, f'static constexpr char m2QuerySource[] = "{stamp.ZERO}";\n' + key
    )
    ino.write_text(text)
    new = stamp.index(output)
    ino.write_text(replace(text, stamp.ZERO, new))
    return new, stamp.index(output)
