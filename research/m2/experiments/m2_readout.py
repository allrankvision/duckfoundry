"""One dedicated local stream for one M2B1 binding and sequential M2P1 calls.

No device address, control API, background reader, retries or reconnection.
Only used with an explicitly supplied socket path and a shadow controller.
"""

import os
import select
import socket
import time

if __package__:
    from .m2_page_reader import HEADER, LIMIT, SIZE
else:
    from m2_page_reader import HEADER, LIMIT, SIZE

SOURCE_ID = b"9bf5e37e69f37de3b1649f90cf0cdfcd40975668f1057659addb9abc8e5a4d25"


def segments():
    if __package__:
        from . import m2_segment_reader
    else:
        import m2_segment_reader
    return m2_segment_reader


def stages():
    if __package__:
        from . import m2_stage_reader
    else:
        import m2_stage_reader
    return m2_stage_reader


def link_reader():
    if __package__:
        from . import m2_link_reader
    else:
        import m2_link_reader
    return m2_link_reader


def refusal():
    if __package__:
        from . import m2_refusal_reader
    else:
        import m2_refusal_reader
    return m2_refusal_reader


def valid_stages(mode):
    # Preserve the original bool API. R1 always includes the D1 page.
    return type(mode) is bool or (
        type(mode) is str and mode in ("refusal", "link", "query", "rx", "budget", "first", "slot")
    )


def startup_query(mode="query"):
    if mode == "slot":
        if __package__:
            from . import m2_slot_profile
        else:
            import m2_slot_profile
        return m2_slot_profile
    if mode == "first":
        if __package__:
            from . import m2_first_reader
        else:
            import m2_first_reader
        return m2_first_reader
    if mode == "budget":
        if __package__:
            from . import m2_budget_reader
        else:
            import m2_budget_reader
        return m2_budget_reader
    if mode == "rx":
        if __package__:
            from . import m2_rx_reader
        else:
            import m2_rx_reader
        return m2_rx_reader
    if mode != "query":
        raise ValueError("not a startup query mode")
    if __package__:
        from . import m2_startup_reader
    else:
        import m2_startup_reader
    return m2_startup_reader


def stage_source(mode):
    if not valid_stages(mode):
        raise ValueError("invalid stage mode")
    if mode in ("query", "rx", "budget", "first", "slot"):
        return startup_query(mode).STAMP
    if mode == "link":
        return link_reader().STAMP
    if mode == "refusal":
        return refusal().STAMP
    return (stages() if mode else segments()).STAMP


def binding_bytes(tag, *, startup=None, with_stages=False):
    if not valid_stages(with_stages) or (with_stages and startup is None):
        raise ValueError("stages require MCU startup")
    if type(tag) is not bytes or len(tag) != 16 or not any(tag):
        raise ValueError("invalid trial tag")
    if startup is not None:
        if type(startup) is not bytes or len(startup) != 16 or len(set(startup)) < 2:
            raise ValueError("invalid MCU startup")
        return b"M2I2" + tag + stage_source(with_stages) + startup
    return b"M2I1" + tag + SOURCE_ID


SLICE = 0.005
BOUND = 256


def acquire(lock, stop, timeout):
    """Avoid sleeping through cancellation while waiting for the control lock."""
    end = time.monotonic() + timeout
    while not stop.is_set():
        left = end - time.monotonic()
        if left <= 0:
            return False
        if lock.acquire(timeout=min(left, SLICE)):
            return True
    raise RuntimeError("controller stopped")


class Readout:
    def __init__(
        self,
        path,
        stop,
        lock,
        *,
        with_incident=False,
        with_voltage=False,
        with_timing=False,
        with_segments=False,
        with_stages=False,
    ):
        if __package__:
            from .m2_incident_reader import END, OFFSET
        else:
            from m2_incident_reader import END, OFFSET
        if not valid_stages(with_stages) or (with_stages and with_segments is not True):
            raise ValueError("stages require segments")
        self.with_stages = with_stages
        self.stamped = with_timing
        self.limit = END if with_incident else OFFSET
        self.voltage_start = END
        if with_voltage:
            if __package__:
                from . import m2_voltage_reader as voltage
            else:
                import m2_voltage_reader as voltage
            if with_incident is not True or END != voltage.OFFSET:
                raise ValueError("voltage requires adjacent incident block")
            self.limit = END + voltage.WORDS
        self.timing_start = self.limit
        if with_timing:
            if __package__:
                from . import m2_tick_reader as timing
            else:
                import m2_tick_reader as timing
            if with_voltage is not True or self.limit != timing.OFFSET:
                raise ValueError("timing requires adjacent voltage block")
            self.limit += timing.WORDS
        self.segment_start = None
        if with_segments:
            g = segments()
            if with_timing is not True or self.limit + 16 != g.OFFSET:
                raise ValueError("segments require timing and terminal gap")
            self.segment_start = g.OFFSET
        import msgpack

        self.codec = msgpack
        self.path = os.fspath(path)
        self.stop = stop
        self.lock = lock
        self.stream = None
        self.seq = 0
        self.closed = False

    def close(self):
        self.closed = True
        if self.stream is not None:
            self.stream.close()

    def _check(self, end):
        if self.stop.is_set():
            raise RuntimeError("controller stopped")
        left = end - time.monotonic()
        if left <= 0:
            raise TimeoutError("readout deadline")
        return min(left, SLICE)

    def _wait(self, end, write):
        sock = [self.stream]
        while True:
            readable, writable, _ = select.select(
                [] if write else sock, sock if write else [], [], self._check(end)
            )
            if readable or writable:
                self._check(end)
                return

    def _exchange(self, method, arg, end):
        self._check(end)
        if self.seq == 0:
            if method != "duck_m2_tag" or type(arg) is not bytes or len(arg) != 16:
                raise ValueError("expected capture tag")
            self.tag = arg
            self.stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.stream.setblocking(False)
            # Abandon a busy listener. Never wait for a replacement session.
            self.stream.connect(self.path)
        else:
            if (
                method != "duck_m2_page"
                or type(arg) is not bytes
                or len(arg) != HEADER.size
            ):
                raise ValueError("expected frozen page")
            magic, tag, ordinal, start, count = HEADER.unpack(arg)
            if (
                magic != b"M2P1"
                or tag != self.tag
                or ordinal != self.seq
                or not 1 <= count <= LIMIT
                or start < 135
                or (
                    start + count > self.limit
                    and not (
                        self.with_stages
                        and count == LIMIT
                        and (
                            start == stages().OFFSET
                            or (self.with_stages in ("budget", "first", "slot") and start == startup_query("budget").OFFSET)
                            or (self.with_stages in ("rx", "budget", "first", "slot") and start == startup_query("rx").OFFSET)
                            or (
                                self.with_stages in ("refusal", "link", "query", "rx", "budget", "first", "slot")
                                and start == refusal().OFFSET
                            )
                        )
                    )
                    and not (
                        self.with_stages in ("first", "slot")
                        and start == startup_query("first").OFFSET
                        and count == startup_query("first").WORDS
                    )
                    and not (
                        self.with_stages in ("link", "query", "rx", "budget", "first", "slot")
                        and start == link_reader().OFFSET
                        and count == link_reader().WORDS
                    )
                    and not (
                        self.segment_start is not None
                        and start >= self.segment_start
                        and start + count
                        <= self.segment_start
                        + segments().HEADER
                        + segments().WIDTH * segments().window.CAPACITY
                    )
                )
                or start < self.voltage_start < start + count
                or start < self.timing_start < start + count
            ):
                raise ValueError("invalid frozen request")
        return self._wire(method, arg, end, self._wait, self._check)

    def terminal_page(self):
        """One final bounded M2Z2 observation on the original, spent stream."""
        if self.closed:
            raise RuntimeError("spent readout")
        self.closed = True
        end = time.monotonic() + 0.2

        def remaining(deadline):
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("terminal page deadline")
            return left

        def wait(deadline, write):
            sock = [self.stream]
            if not any(
                select.select(
                    [] if write else sock,
                    sock if write else [],
                    [],
                    remaining(deadline),
                )
            ):
                raise TimeoutError("terminal page deadline")
            remaining(deadline)

        try:
            if (
                self.segment_start != 4202
                or self.seq < 2
                or self.stream is None
                or not self.stop.is_set()
                or self.lock._is_owned()
            ):
                raise RuntimeError("not a stopped segment readout")
            if select.select([self.stream], [], [], 0)[0]:
                raise ValueError("stale terminal input")
            request = HEADER.pack(b"M2P1", self.tag, self.seq, 4186, 16)
            return self._wire(
                "duck_m2_page", request, end, wait, remaining, terminal=True
            )
        finally:
            self.close()

    def _wire(self, method, arg, end, wait, check, *, terminal=False):
        self.seq += 1
        wire = self.codec.packb([0, self.seq, method, [arg]], use_bin_type=True)
        while wire:
            wait(end, True)
            try:
                sent = self.stream.send(wire)
            except BlockingIOError:
                continue
            if sent == 0:
                raise ConnectionError("readout send failed")
            wire = wire[sent:]
        parser = self.codec.Unpacker(
            raw=False,
            max_buffer_size=BOUND,
            max_array_len=4,
            max_map_len=0,
            max_bin_len=SIZE,
            max_str_len=0,
        )
        total = 0
        while total < BOUND:
            wait(end, False)
            try:
                chunk = self.stream.recv(BOUND - total)
            except BlockingIOError:
                continue
            if not chunk:
                raise ConnectionError("readout disconnected")
            total += len(chunk)
            parser.feed(chunk)
            try:
                packet = next(parser)
            except StopIteration:
                continue
            if (
                parser.tell() != total
                or type(packet) is not list
                or len(packet) != 4
                or type(packet[0]) is not int
                or type(packet[1]) is not int
                or packet[:3] != [1, self.seq, None]
            ):
                raise ValueError("invalid readout envelope")
            value = packet[3]
            if self.seq == 1:
                if self.stamped:
                    startup = None
                    if self.segment_start is not None:
                        if type(value) is not bytes or len(value) != 100:
                            raise ValueError("expected M2I2")
                        startup = value[84:]
                    if type(value) is not bytes or value != binding_bytes(
                        arg, startup=startup, with_stages=self.with_stages
                    ):
                        raise ValueError("wrong MCU source or trial")
                elif type(value) is not int or not 0 <= value < 2**32:
                    raise ValueError("invalid binding reply")
            elif (
                type(value) is not bytes
                or len(value) != SIZE
                or not (value.startswith(arg) or (terminal and value == bytes(SIZE)))
            ):
                raise ValueError("invalid page reply")
            check(end)
            return value
        raise ValueError("oversized readout")

    def call(self, method, arg, *, timeout):
        if self.closed:
            raise RuntimeError("spent readout")
        try:
            if self.lock._is_owned():
                raise RuntimeError("readout under controller lock")
            if not 0 < timeout <= 0.2:
                raise ValueError("invalid request budget")
            return self._exchange(method, arg, time.monotonic() + timeout)
        except BaseException:
            self.close()
            raise
