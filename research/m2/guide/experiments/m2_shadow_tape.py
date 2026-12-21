"""Bounded host timing records for a DISARM-only, single-boot M2 bench study.

No commands, device selection, clocks from the network, or hot-path file writes.
The first callback primes the one-frame delay. Stop after the MCU seals, not
on the final measured packet. Keep the real sequence holes in the export.
"""

import gc
import hashlib
import struct
import time

RX = struct.Struct("<16I2Q")
TX = struct.Struct("<5I2Q")
GC = struct.Struct("<I2Q")
PAGE = 256 * 1024
START = 2000
FINISH = 183350


class ShadowTape:
    def __init__(self, limits=(190000, 96000, 20000)):
        self.blocks = [
            bytearray(f.size * n) for f, n in zip((RX, TX, GC), limits, strict=True)
        ]
        self.used = [0, 0, 0]
        self.previous = None
        self.collection = None
        self.error = 0
        self.stopped = False

    def feedback(self, old, row, shadow):
        # The release calls the observer BEFORE publishing the new feedback.
        # Pair the previous raw object with its own saved callback timestamps.
        if self.stopped:
            return
        previous = self.previous
        self.previous = row
        if previous is None or previous["seq"] < START:
            return
        if (
            old is None
            or old.seq != previous["seq"]
            or old.sample_us != previous["sample_us"]
        ):
            self.error |= 1
            return
        try:
            offset = self.used[0]
            RX.pack_into(
                self.blocks[0],
                offset,
                old.seq,
                old.sample_us,
                old.imu_us,
                old.command_seq,
                old.command_age_us,
                old.period_us,
                old.work_us,
                old.flags,
                old.mask,
                old.overruns,
                old.report_drops,
                old.invalid_commands,
                old.bad_checksum_mask,
                old.unexpected_length_mask,
                old.invalid_position_mask,
                int(
                    old.servo_errors is None
                    or len(old.servo_errors) != 15
                    or any(old.servo_errors)
                )
                | (int(not shadow) << 1),
                previous["rx_ns"],
                previous["ns"],
            )
            self.used[0] += RX.size
        except (struct.error, OverflowError, KeyError, TypeError, AttributeError):
            self.error |= 2

    def sent(self, fb, seq, mode, missed, begin, end):
        if self.stopped or fb is None or fb.seq < START:
            return
        try:
            offset = self.used[1]
            TX.pack_into(
                self.blocks[1],
                offset,
                seq,
                fb.seq,
                fb.sample_us,
                mode,
                missed,
                begin,
                end,
            )
            self.used[1] += TX.size
        except (struct.error, OverflowError, TypeError, AttributeError):
            self.error |= 4

    def collection_event(self, phase, info):
        if self.stopped:
            return
        if phase == "start":
            self.collection = time.monotonic_ns()
        elif self.collection is not None:
            try:
                GC.pack_into(
                    self.blocks[2],
                    self.used[2],
                    info["generation"],
                    self.collection,
                    time.monotonic_ns(),
                )
                self.used[2] += GC.size
            except (struct.error, OverflowError, KeyError, TypeError):
                self.error |= 8
            self.collection = None

    def attach(self, c):
        # These two release callbacks already run under the controller lock.
        with c.lock:
            if self.stopped or getattr(c, "_m2_taped", False):
                raise ValueError("single-use timing observer")
            original_rx = c._observe_passive_seat
            original_tx = c._send_motion_locked

            def receive(row):
                self.feedback(c.feedback, row, c.mode == "shadow" and not c.arm_pending)
                return original_rx(row)

            def transmit(fb, command_mode, target):
                begin = time.monotonic_ns()
                result = original_tx(fb, command_mode, target)
                self.sent(
                    fb, c.seq, command_mode, c.loop_missed, begin, time.monotonic_ns()
                )
                return result

            c._observe_passive_seat = receive
            c._send_motion_locked = transmit
            c._m2_taped = True
            gc.callbacks.append(self.collection_event)

    def stop(self, c):
        with c.lock:
            fb = c.feedback
            if (
                not fb
                or fb.seq < FINISH
                or c.mode != "shadow"
                or c.arm_pending
                or fb.enabled
                or not 0 <= time.monotonic() - c.rx_time < 0.075
            ):
                raise ValueError("need fresh unloaded feedback after the measurement")
            if not self.stopped:
                self.stopped = True
                if self.collection_event in gc.callbacks:
                    gc.callbacks.remove(self.collection_event)
                self.previous = None

    def view(self, index):
        if not self.stopped or type(index) is not int or index not in (0, 1, 2):
            raise ValueError("no frozen timing record")
        return memoryview(self.blocks[index])[: self.used[index]]

    def info(self):
        return {
            "format": "M2T1",
            "bytes": list(self.used),
            "error": self.error,
            "sha256": [hashlib.sha256(self.view(i)).hexdigest() for i in range(3)],
            "page": PAGE,
            "hardware_clearance": False,
        }

    def page(self, index, offset):
        v = self.view(index)
        if type(offset) is not int or not 0 <= offset < len(v) or offset % PAGE:
            raise ValueError("invalid page offset")
        return bytes(v[offset : offset + PAGE])
