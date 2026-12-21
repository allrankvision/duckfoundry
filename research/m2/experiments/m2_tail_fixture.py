"""Opt-in host simulator patch. Never modify a release sketch or a board."""


def patch(lib, replace):
    header = lib / "seriallink/link.h"
    source = lib / "seriallink/link.cpp"
    h = replace(
        header.read_text(),
        "    struct Slot {",
        """    struct Slot {
        bool freshStateTail = false;""",
    )
    h = replace(
        h,
        "class Link {\npublic:",
        """class Link {
public:
    unsigned sharedTails = 0;
    bool splitPair = false;
    unsigned sharedPairs = 0;
    bool appendPair(const uint8_t* data, size_t len);
    bool allowFullTail = false;
    bool allowOpenTail = true;
    bool canAppendDiagnostic(const uint8_t* data, size_t len) const;""",
    )
    mark = "size_t Link::write(const uint8_t* data, size_t len) {"
    code = replace(
        source.read_text(),
        mark,
        r"""// Called only by the simulator's packet writer under its session lock.
// Keep the original two-slot admission check even if one more slot suffices.
bool Link::appendPair(const uint8_t* data, size_t len) {
    static const uint8_t pair[] = "\x93\x02\xa9" "duck_pair" "\x91\xc4\xf8";
    static const uint8_t state[] = "\x93\x02\xaa" "duck_state" "\x91\xc4\xf6" "DQS2";
    if (!splitPair || st != State::Established || len != 263 || negMaxPayload != 256 ||
        negWindow != 4 || txCount != 2 || txSent || writable() < len ||
        memcmp(data, pair, sizeof(pair)-1)) return false;
    const Slot& head = slots[txBase];
    Slot& tail = slots[(txBase+1)%SERIALLINK_WINDOW];
    if (!tail.freshStateTail || tail.len != 6 || head.len != 256 ||
        memcmp(head.data, state, sizeof(state)-1) ||
        memcmp(head.data+24, data+15, 4)) return false; // same DQS2 and survey seq
    // Exactly one complete slot fits under the original admission check.
    // Use Link's allocator, including its unwrapped segment counter.
    if (write(data+7,256) != 256) return false;
    memcpy(tail.data+6,data,7);
    tail.len=13;
    tail.freshStateTail=false;
    ++sharedPairs;
    return true;
}

bool Link::canAppendDiagnostic(const uint8_t* data, size_t len) const {
    static const uint8_t diag[] = "\x93\x02\xb0" "duck_diagnostics" "\x91\xc4\x6c";
    if (st != State::Established || len != 130 || negMaxPayload != 256 ||
        txSent >= txCount || txCount > sendLimit() ||
        (txCount == sendLimit() ? !(allowFullTail && txCount == 4) : !allowOpenTail) ||
        memcmp(data, diag, sizeof(diag)-1)) return false;
    const Slot& tail = slots[(txBase + txCount - 1) % SERIALLINK_WINDOW];
    return tail.freshStateTail && tail.len == 6 && tail.len + len <= negMaxPayload;
}

"""
        + mark,
    )
    code = replace(
        code,
        "    while (done < len && txCount < limit) {",
        r"""
    // No new sequence or window credit. Recheck before modifying the slot.
    static const uint8_t state[] = "\x93\x02\xaa" "duck_state" "\x91\xc4\xf6";
    if (canAppendDiagnostic(data, len)) {
        Slot& tail = slots[(txBase + txCount - 1) % SERIALLINK_WINDOW];
        memcpy(tail.data + tail.len, data, len);
        tail.len += len;
        tail.freshStateTail = false;
        ++sharedTails;
        return len;
    }
    while (done < len && txCount < limit) {""",
    )
    code = replace(
        code,
        "        s.len = uint16_t(size);",
        """        s.len = uint16_t(size);
        s.freshStateTail = len == 262 && done == 256 && size == 6 &&
            !memcmp(data, state, sizeof(state)-1);""",
    )
    code = replace(
        code,
        "        const Slot& s = slots[(txBase + txSent) % SERIALLINK_WINDOW];",
        """        Slot& s = slots[(txBase + txSent) % SERIALLINK_WINDOW];
        // Retransmission rewinds txSent. Never reopen an emitted slot.
        s.freshStateTail = false;""",
    )
    header.write_text(h)
    source.write_text(code)


def patch_transport(lib, replace):
    transport = lib / "seriallink_transport.h"
    # Remain inside tryWritePacket's mutex, after the ready/session checks.
    code = replace(
        transport.read_text(),
        "else if (link.writable() < len) result = 3;",
        "else if (link.writable() < len && !link.canAppendDiagnostic(data, len)) result = 3;",
    )
    # The window tracer uses a second if after recording the pre-write
    # snapshot. Short-circuit its write on success, never write both ways.
    transport.write_text(
        replace(code, "if (!result && link.write(data, len) != len)",
                "if (!result && !link.appendPair(data, len) && link.write(data, len) != len)")
    )
