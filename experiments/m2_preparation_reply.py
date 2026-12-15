"""Preparation reply diagnostics. No command transport or device access.

BUS is the C++ fragment exercised by the parser tests. It runs inside an
already delimited receive window, before another attempt can replace the
first observation. Its caller owns the bounded packet buffer, selected
axis, requested register, payload length and parser state.
"""

# Bit 31 marks a setup diagnostic. Lower bytes are code, received ID, address.
# Save the first defect across attempts, before later valid replies update
# readRegister's temporary values. The existing health checks remain in force.
BUS = """
struct PreparationReplies {
  uint32_t first;
  uint8_t id, address, count;
  bool watching, received;
  uint16_t payload;
  void incomplete() {
    if (watching && !first && servoParserFlag)
      first = 0x86000000u | (uint32_t(address) << 16) | (uint32_t(id) << 8);
  }
  void capture(uint8_t sid, uint8_t length, const uint8_t* rx, bool valid) {
    if (!watching || first) return;
    const uint8_t code = rx[4];
    const bool echo = (count && length == 4 && code == 2 &&
                       rx[5] == address && rx[6] == count) ||
                      (!count && length == 5 && code == 3 && rx[5] == address);
    const uint8_t reason = !valid ? 1 : sid != id ? 2 : echo ? 3 :
                           length != count + 2 && length != 2 ? 5 :
                           code ? 4 : length != count + 2 ? 5 : 0;
    if (!reason && count) {
      const uint16_t data = rx[5] | (count == 2 ? uint16_t(rx[6]) << 8 : 0);
      if (received && data != payload)
        first = 0x87000000u | (uint32_t(address) << 16) | (uint32_t(sid) << 8);
      received = true;
      payload = data;
    }
    if (reason) first = 0x80000000u | (uint32_t(reason) << 24) |
                        (uint32_t(address) << 16) | (uint32_t(sid) << 8) | code;
  }
};
static PreparationReplies preparationReplies = {};

"""

REASONS = {
    1: "checksum",
    2: "unexpected_id",
    3: "possible_echo",
    4: "nonzero_header",
    5: "unexpected_shape",
    6: "partial",
    7: "conflicting_payload",
    8: "invalid_length",
}


def decode_preparation_word(word):
    """Interpret the first defect in a guarded preparation step.

    The status byte of a damaged packet, unexpected shape, or possible echo
    is not reliable evidence of an alarm. Even a valid header cannot prove a
    physical cause. Legacy untagged gain values do not carry this evidence.
    """
    if type(word) is not int or not 0x80000000 <= word <= 0xFFFFFFFF:
        raise ValueError("missing preparation diagnostic")
    tag = (word >> 24) & 0x7F
    low = word & 255
    if tag not in REASONS or (tag == 4 and not low):
        raise ValueError("invalid preparation diagnostic")
    return {
        "defect": REASONS[tag],
        "address": (word >> 16) & 255,
        "reply_id": (word >> 8) & 255 if tag not in (6, 7) else None,
        "header": low if tag == 4 else None,
        "invalid_length": low if tag == 8 else None,
        "raw_low_byte": low,
        "hardware_clearance": False,
        "root_cause": None,
    }
