"""Pair the archived exclusive queue with a frozen goal. No hardware I/O."""

from m2_fifo_join import compile_case, generated, replace, with_goal


def fixture(guarded):
    code = replace(
        generated(),
        "  observation->filled(nowUs,n);",
        "  observation->filled(nowUs,n); afterFill();",
    )
    if guarded:
        code = with_goal(code)
    return "static void afterFill();\n" + code


def run(guarded, sanitize=False):
    return compile_case("m2_fifo_payload.cpp", fixture(guarded), sanitize)


def expected(mode, index):
    packet = bytearray.fromhex("fffffe6d832a06")
    for i in range(15):
        value = 2001 + 5 * i
        if mode == 9 and i in (0, 14):
            value = 0 if i == 0 else 4095
        if mode == 7 and i == index:
            value += 1
        if mode == 10 and not i:
            value = 4095
        packet.append((10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34)[i])
        packet.extend(value.to_bytes(2, "little") + bytes(4))
    packet.append(255 - sum(packet[2:]) % 256)
    if mode in (1, 6):
        packet[index] ^= 1
    if mode in (2, 3, 4, 5):
        a, b = {2: (7, 14), 3: (8, 15), 4: (8, 10), 5: (8, 12)}[mode]
        packet[a], packet[b] = packet[b], packet[a]
    return bytes(packet)


def review(data, guarded):
    seen = set()
    for line in data.splitlines():
        *numbers, raw = line.split(" ")
        base, mode, index, size, writes, stopped = map(int, numbers)
        key = base, mode, index
        if key in seen:
            raise ValueError("duplicate trial")
        seen.add(key)
        reject = guarded and mode not in (0, 8, 9)
        want = (index if mode == 6 else 0) if reject else 113
        if (size, writes, stopped) != (
            want,
            int(not reject),
            int(reject),
        ) or bytes.fromhex(raw) != expected(mode, index)[:want]:
            raise ValueError(f"unexpected bytes or status {key}")
    cases = {(m, 0) for m in (0, 2, 3, 4, 5, 8, 9, 10)}
    cases.update((1, i) for i in range(113))
    cases.update((6, i) for i in range(1, 113))
    cases.update((7, i) for i in range(15))
    if seen != {(b, m, i) for b in (0, 2**32 - 15000, 2**33 + 1) for m, i in cases}:
        raise ValueError("incomplete trials")
    return len(seen)
