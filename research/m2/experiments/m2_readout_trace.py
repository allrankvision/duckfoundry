"""Stage the one-slot diagnostic response candidate on a fresh DISARM sketch."""

import argparse
from pathlib import Path

if __package__:
    from . import m2_page_trace as page
else:
    import m2_page_trace as page

LIB = page.binding.consume.window.LIB
replace = page.binding.consume.replace

PUMP = """        // The ordinary update thread alone owns the pending reply.
        auto service = [&]() {
            pendingReply.service(current_session(), k_uptime_get_32(),
                [&](const uint8_t* bytes, size_t count, uint32_t expected) -> uint8_t {
                    if (k_mutex_lock(&write_mutex, K_NO_WAIT) != 0) return 1;
                    uint8_t reason = 5;
                    if (link_transport)
                        link_transport->tryWritePacket(bytes, count, expected, &reason,
                            nullptr, nullptr, false, true);
                    k_mutex_unlock(&write_mutex);
                    return reason;
                });
        };
        service();
"""

ROUTES = """        // The original send_response does nothing for notifications.
        if (req.type == NOTIFY_MSG) return;
        if (req.type == CALL_MSG && (req.method == "duck_m2_page" ||
            req.method == "duck_m2_tag" || req.method == "duck_m2_read")) {
            if (pendingReply.offer(reinterpret_cast<const uint8_t*>(req.packer.data()),
                    req.packer.size(), session, k_uptime_get_32())) service();
            return;
        }
"""


def stage(source, output):
    page.stage(source, output)
    lib = output / LIB
    slot = Path(__file__).with_name("m2_reply_slot.h")
    (lib / slot.name).write_bytes(slot.read_bytes())
    bridge = lib / "bridge.h"
    text = replace(
        bridge.read_text(),
        "class BridgeClass {",
        '#include "m2_reply_slot.h"\nclass BridgeClass {\n    m2reply::Slot pendingReply;',
    )
    a = text.index("    void update() {")
    b = text.index("    template<typename... Args>", a)
    function = replace(
        text[a:b], "        check_session();", "        check_session();\n" + PUMP
    )
    mark = "        // Lock write mutex"
    bridge.write_text(
        text[:a] + replace(function, mark, ROUTES + "\n" + mark) + text[b:]
    )
    # Only response attempts select K_NO_WAIT. Retain the original timeout,
    # retry budget and packet accounting in the DISARM notification path.
    transport = lib / "seriallink_transport.h"
    text = transport.read_text()
    a = text.index("    bool tryWritePacket(")
    b = text.index("    size_t read(", a)
    method = replace(
        text[a:b],
        "bool retrying = false)",
        "bool retrying = false, bool immediate = false)",
    )
    method = replace(
        method,
        "k_mutex_lock(&mutex, K_MSEC(1))",
        "k_mutex_lock(&mutex, immediate ? K_NO_WAIT : K_MSEC(1))",
    )
    transport.write_text(text[:a] + method + text[b:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stage(args.source, args.output)
