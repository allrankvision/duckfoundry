"""Single-use association of frozen DISARM data with a host capture.

No launcher. The caller owns the offline controller, monotonic clock and Linux
boot identity source. The 16-byte per-run tag is for accidental mixing, never
an identity credential, replay protection or permission for a powered session.
"""

import hashlib
import json
import os
import struct
import threading
import time
import uuid
from typing import NamedTuple

if __package__:
    from . import m2_consume_reader as mcu
    from . import m2_host_timing as host
    from . import m2_incident_reader as incident
    from . import m2_readout as readout
    from . import m2_tick_reader as timing
    from . import m2_window_reader as window
else:
    import m2_consume_reader as mcu
    import m2_host_timing as host
    import m2_incident_reader as incident
    import m2_readout as readout
    import m2_tick_reader as timing
    import m2_window_reader as window

require = window.require
OFFSET, WIDTH, MAGIC = 3239, 14, 0x4D324231
# Pinned rt02 seriallink/frame.cpp up to the sketch's configured maximum.
RATES = {
    115200,
    230400,
    460800,
    500000,
    576000,
    921600,
    1000000,
    1152000,
    1500000,
    2000000,
}


class _Origin(NamedTuple):
    controller: object
    bridge: object
    trace: host.Trace
    tag: uuid.UUID
    stop: object
    client: object


def validate_session(initial, link, commands):
    sid, reconnects, bound_at = initial[5:8]
    n, first, last, changes, invalid = initial[9:]
    require(
        sid == commands["session"]
        and link["session"] in (None, sid)
        and all(w.reconnects == reconnects for w in commands["writes"]),
        "inconsistent board session",
    )
    window.elapsed(bound_at, commands["takes"][0].take_us)
    missed = sum(row["reason"] in (1, 2) for row in link["attempts"])
    require(n and n + missed == link["calls"], "incomplete baud evidence")
    require(
        not changes and not invalid and first == last and first in RATES,
        "unstable or unknown link rate",
    )
    return first, n, missed


def _digest(bundle):
    # Local transfer integrity only. This is not proof of device identity.
    return hashlib.sha256(
        json.dumps(
            bundle, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def review_voltage(receipt, raw, *, segment_links=None):
    """Rebuild the joint result from saved MCU blocks and the exported host file."""
    if __package__:
        from . import m2_voltage_reader as voltage
    else:
        import m2_voltage_reader as voltage
    require(type(receipt) is dict and "voltage" in receipt, "missing voltage bundle")
    body = receipt.copy()
    require(body.pop("bundle_sha256", None) == _digest(body), "changed bundle")
    events = host.decode(raw)
    require(
        receipt["host"]
        == {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "rows": len(events),
            "bytes": len(raw),
        },
        "different host trace",
    )
    bundle = receipt["voltage"]
    require(
        bundle["eligible_for_acceptance"] is False
        and bundle["epoch"] == events[0].epoch,
        "wrong voltage epoch",
    )
    rt, detail, consume, marker, ring, values = map(window.checked, bundle["blocks"])
    require(
        len(marker) == WIDTH
        and marker[0] == MAGIC
        and marker[8] == 2999
        and struct.pack("<4I", *marker[1:5]).hex() == receipt["tag"],
        "wrong voltage marker",
    )
    link = window.decode(detail, rt)
    commands = mcu.decode(consume)
    validate_session(marker, link, commands)
    records = incident.decode(ring, marker, link["attempts"], commands)
    report = voltage.decode(values)
    require(records["final_tick"] >= report["last"], "truncated voltage window")
    joint = mcu.correlate(raw, consume)
    joint["incident"] = incident.correlate(events, records)
    require(joint["matched"] and joint == receipt["join"], "different voltage join")
    published = {e.source for e in events if e.outcome == host.PUBLISHED}
    report["published_in_window"] = sum(
        report["first"] <= seq <= report["last"] for seq in published
    )
    if "timing" in bundle:
        report["timing"] = timing.decode(bundle["timing"])
        timing.cross_check(report["timing"], records, commands)
        if "stages" in receipt:
            reply = bytes.fromhex(receipt["binding_reply"])
            mode = (
                "slot" if "slot_drain" in receipt else
                "first" if "first_budget" in receipt else
                "budget" if "budget" in receipt else
                "rx" if "rx" in receipt else "query"
                if "preflight" in receipt
                else "link"
                if "link" in receipt
                else "refusal"
                if "refusal" in receipt
                else True
            )
            require(
                reply
                == readout.binding_bytes(
                    bytes.fromhex(receipt["tag"]), startup=reply[84:], with_stages=mode
                ),
                "wrong stage identity",
            )
            report["stages"] = readout.stages().joint(
                receipt["stages"],
                bytes.fromhex(receipt["binding_reply"])[84:],
                records,
                report["timing"],
            )
            if "refusal" in receipt:
                report["refusal"] = readout.refusal().joint(
                    receipt["refusal"],
                    reply[84:],
                    records,
                    receipt["stages"],
                    link["attempts"],
                )
    require("refusal" not in receipt or "refusal" in report, "missing refusal context")
    if "preflight" in receipt:
        value = receipt["preflight"]
        require(
            type(value) is str
            and len(value) == 456
            and "link" in receipt
            and "refusal" in report,
            "invalid preflight record",
        )
        packed = bytes.fromhex(value)
        original = packed[:212]
        query = readout.startup_query(mode)
        require(
            packed.hex() == value
            and query.identify(original) == reply[84:]
            and query.trial_tag(original, packed[212:]).hex == receipt["tag"],
            "different preflight trial",
        )
        report["preflight"] = original.hex()
    if "link" in receipt:
        require(
            "refusal" in report and segment_links is not None, "missing link context"
        )
        report["link"] = readout.link_reader().decode(
            receipt["link"], marker, startup=reply[84:], link_ids=segment_links
        )
    if "rx" in receipt:
        require("preflight" in report and "link" in report and "segments" in receipt,
                "missing RX context")
        attempts = decode_segments(receipt["segments"], detail, rt, marker,
                                   bytes.fromhex(receipt["tag"]), reply[84:], segment_links)
        report["rx"] = rx_join().join(receipt["rx"], receipt["refusal"], reply[84:],
                                      records, marker[5], attempts)
    require("slot_drain" not in receipt or "first_budget" in receipt, "missing C3 first-refusal page")
    require("first_budget" not in receipt or "budget" in receipt, "missing J2 aggregate")
    if "budget" in receipt:
        require("rx" in report, "missing J1 context")
        report["budget"] = review_budget(
            mode, receipt, reply[84:], records, report["timing"],
            report["stages"], report["refusal"], report["rx"]
        )
    return report


def review_budget(mode, pages, boot, incident, timing, stages, refusal, transport):
    args = (pages["budget"], boot, incident, timing, stages, refusal, transport)
    if mode in ("first", "slot"):
        return readout.startup_query("first").joint(pages["first_budget"], *args)
    require(mode == "budget" and "first_budget" not in pages, "wrong budget variant")
    return readout.startup_query(mode).joint(*args)


def rx_join():
    if __package__:
        from . import m2_rx_join
    else:
        import m2_rx_join
    return m2_rx_join


def slot_drain():
    if __package__:
        from . import m2_slot_drain
    else:
        import m2_slot_drain
    return m2_slot_drain


class Capture:
    """Associate only events from our own recorder and original process."""

    def __init__(
        self,
        controller,
        clock,
        boot_id,
        *,
        capacity=524288,
        readout_path=None,
        with_incident=False,
        with_voltage=False,
        with_timing=False,
        segment_links=None,
        with_stages=False,
        preflight=None,
    ):
        require(
            type(with_voltage) is bool
            and (
                not with_voltage or (with_incident is True and readout_path is not None)
            ),
            "voltage needs dedicated paged incident capture",
        )
        require(
            type(with_timing) is bool and (not with_timing or with_voltage),
            "timing needs voltage",
        )
        if segment_links is not None:
            segment_links = tuple(window.checked(segment_links))
            require(
                with_timing and len(segment_links) == 2,
                "segments require timing and a link pair",
            )
        require(
            readout.valid_stages(with_stages)
            and (not with_stages or segment_links is not None),
            "stages require segments",
        )
        require((with_stages in ("query", "rx", "budget", "first", "slot")) == (preflight is not None), "preflight mode")
        self._preflight = preflight
        tag = uuid.uuid4()
        if preflight is not None:
            self._nonce = tag.bytes
            tag = readout.startup_query(with_stages).trial_tag(preflight, self._nonce)
        self._with_stages = with_stages
        if with_stages == "slot":
            require(readout_path is not None, "C3 requires a dedicated stream")
            self._slot = slot_drain()
        self._segment_links = segment_links
        self.startup = None
        self._with_timing = with_timing
        self._with_voltage = with_voltage
        self._with_incident = with_incident
        self.__origin = _Origin(
            controller,
            controller.bridge,
            host.Trace(controller.lock, capacity, owner=controller),
            tag,
            controller.stop_event,
            readout.Readout(
                readout_path,
                controller.stop_event,
                controller.lock,
                with_incident=with_incident,
                with_voltage=with_voltage,
                with_timing=with_timing,
                with_segments=segment_links is not None,
                with_stages=with_stages,
            )
            if readout_path is not None
            else None,
        )
        self.clock = clock
        self.boot_id = boot_id
        self.pid = os.getpid()
        self.boot = uuid.UUID(boot_id())
        require(self.boot.int, "missing host boot")
        self._guard = threading.Lock()
        self.used = False
        self.ready = False
        self.epoch = self._early()
        # Never rebind or retry after an ambiguous outcome. A capture begun
        # before a restart must be abandoned, even with a matching session ID.
        try:
            reply = self.rpc.call("duck_m2_tag", self.tag.bytes, timeout=0.2)
            if with_timing:
                if segment_links is not None:
                    require(type(reply) is bytes and len(reply) == 100, "expected M2I2")
                    self.startup = reply[84:]
                    if preflight is not None:
                        require(
                            readout.startup_query(with_stages).identify(preflight) == self.startup,
                            "MCU startup changed before dispatch",
                        )
                require(
                    type(reply) is bytes
                    and reply
                    == readout.binding_bytes(
                        self.tag.bytes, startup=self.startup, with_stages=with_stages
                    ),
                    "wrong MCU source or trial",
                )
                self._binding_reply = reply
                if with_stages == "slot":
                    self._slot_stream = self.rpc.stream
            else:
                require(window.checked([reply]) == [MAGIC], "binding failed")
            require(self.epoch == self._early(), "session changed while binding")
            self._identity()
            self.ready = True
        except BaseException:
            self.close()
            raise

    def close(self):
        self.ready = False
        if self.__origin.client is not None:
            self.__origin.client.close()
            if hasattr(self, "_slot_stream") and self._slot_stream is not self.rpc.stream:
                self._slot_stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @property
    def rpc(self):
        return self.__origin.client or self.__origin.bridge

    def acquire(self, timeout):
        if self.__origin.client is not None:
            return readout.acquire(self.trace.lock, self.__origin.stop, timeout)
        return self.trace.lock.acquire(timeout=timeout)

    @property
    def tag(self):
        return self.__origin.tag

    @property
    def controller(self):
        return self.__origin.controller

    @property
    def trace(self):
        return self.__origin.trace

    def _identity(self):
        if hasattr(self, "_slot_stream"):
            require(self.rpc.stream is self._slot_stream, "C3 stream replaced")
        require(
            self.controller.bridge is self.__origin.bridge
            and self.controller.lock is self.trace.lock
            and self.controller.stop_event is self.__origin.stop,
            "controller replaced",
        )
        require(
            self.pid == os.getpid() and uuid.UUID(self.boot_id()) == self.boot,
            "host restarted",
        )

    def _early(self):
        c = self.controller
        if not self.acquire(0.2):
            raise TimeoutError("capture lock")
        try:
            f = c.feedback
            require(
                c.mode == "shadow"
                and not getattr(c, "bridge_recovery", None)
                and not c.arm_pending
                and not c.stop_event.is_set()
                and f
                and not f.enabled
                and 0 < f.seq < 2999
                and 0 <= self.clock() - c.rx_time < 0.075,
                "not early unloaded feedback",
            )
            return c.trace_epoch
        finally:
            self.trace.lock.release()

    def check_epoch(self, controller):
        require(
            controller is self.controller
            and not getattr(controller, "bridge_recovery", None)
            and controller.trace_epoch == self.epoch
            and controller.bridge is self.__origin.bridge
            and controller.lock is self.trace.lock
            and controller.stop_event is self.__origin.stop,
            "host epoch changed",
        )

    def read(self, read):
        return self.read_marker(window.scalar_span(read))

    def read_marker(self, span):
        raw = window.checked(span(OFFSET, WIDTH))
        require(
            raw[0] == MAGIC and struct.pack("<4I", *raw[1:5]) == self.tag.bytes,
            "missing or different capture",
        )
        require(raw[8] == 2999 and raw[5] != window.MASK, "wrong capture boundary")
        return raw

    def finish(self, read, initial, blocks):
        return self.finish_spans(window.scalar_span(read), initial, blocks)

    def finish_spans(self, span, initial, blocks):
        if self._with_incident:
            blocks["incident"] = incident.read_spans(span, initial, blocks)
        if self._with_voltage:
            if __package__:
                from . import m2_voltage_reader as voltage
            else:
                import m2_voltage_reader as voltage
            require(
                blocks["incident"]["decoded"]["final_tick"]
                >= voltage.FIRST + voltage.LENGTH - 1,
                "capture ended before voltage window",
            )
            blocks["voltage"] = voltage.read_spans(span)
            if self._with_timing:
                blocks["timing"] = timing.read_spans(span)
                timing.cross_check(
                    blocks["timing"]["decoded"],
                    blocks["incident"]["decoded"],
                    blocks["consume"]["decoded"],
                )
        if self._segment_links is not None:
            g = readout.segments()
            words = window.read_twice(span, g.OFFSET, g.HEADER, g.length, "M2G2")
            blocks["segments"] = {
                "words": words,
                "decoded": decode_segments(
                    words,
                    blocks["words"],
                    blocks["rt"],
                    initial,
                    self.tag.bytes,
                    self.startup,
                    self._segment_links,
                ),
            }
        if self._with_stages:
            reader = readout.stages()
            words = window.checked(span(reader.OFFSET, 40))
            require(
                words == window.checked(span(reader.OFFSET, 40)),
                "unstable stage timing",
            )
            blocks["stages"] = {
                "words": words,
                "decoded": reader.joint(
                    words,
                    self.startup,
                    blocks["incident"]["decoded"],
                    blocks["timing"]["decoded"],
                ),
            }
        if self._with_stages in ("refusal", "link", "query", "rx", "budget", "first", "slot"):
            reader = readout.refusal()
            words = window.checked(span(reader.OFFSET, 40))
            require(
                words == window.checked(span(reader.OFFSET, 40)),
                "unstable refusal timing",
            )
            blocks["refusal"] = {
                "words": words,
                "decoded": reader.joint(
                    words,
                    self.startup,
                    blocks["incident"]["decoded"],
                    blocks["stages"]["words"],
                    blocks["decoded"]["attempts"],
                ),
            }
        if self._with_stages in ("link", "query", "rx", "budget", "first", "slot"):
            reader = readout.link_reader()
            words = window.checked(span(reader.OFFSET, reader.WORDS))
            require(
                words == window.checked(span(reader.OFFSET, reader.WORDS)),
                "unstable L1",
            )
            blocks["link"] = {
                "words": words,
                "decoded": reader.decode(
                    words, initial, startup=self.startup, link_ids=self._segment_links
                ),
            }
        if self._with_stages in ("rx", "budget", "first", "slot"):
            offset = readout.startup_query("rx").OFFSET
            words = window.checked(span(offset, 40))
            require(words == window.checked(span(offset, 40)), "unstable X1")
            blocks["rx"] = {
                "words": words,
                "decoded": rx_join().join(
                    words, blocks["refusal"]["words"], self.startup,
                    blocks["incident"]["decoded"], initial[5], blocks["segments"]["decoded"]
                ),
            }
        if self._with_stages in ("budget", "first", "slot"):
            reader = readout.startup_query("budget")
            words = window.checked(span(reader.OFFSET, 40))
            require(words == window.checked(span(reader.OFFSET, 40)), "unstable J1")
            pages = {"budget": words}
            if self._with_stages in ("first", "slot"):
                reader = readout.startup_query("first")
                first = window.checked(span(reader.OFFSET, reader.WORDS))
                require(first == window.checked(span(reader.OFFSET, reader.WORDS)), "unstable J2")
                blocks["first_budget"] = {"words": first}
                pages["first_budget"] = first
            blocks["budget"] = {
                "words": words,
                "decoded": review_budget(
                    self._with_stages, pages, self.startup, blocks["incident"]["decoded"],
                    blocks["timing"]["decoded"], blocks["stages"]["decoded"],
                    blocks["refusal"]["decoded"], blocks["rx"]["decoded"],
                ),
            }
        require(initial == self.read_marker(span), "unstable M2B1")
        # The last counter can legitimately be zero. A disconnected endpoint
        # returning zero there cannot stand in for the final live magic.
        require(window.checked(span(OFFSET, 1)) == [MAGIC], "capture disappeared")
        self._identity()
        first, n, missed = validate_session(
            initial, blocks["decoded"], blocks["consume"]["decoded"]
        )
        return {
            "words": initial,
            # A full replay of the marker and clock state after a reboot
            # cannot be excluded by these diagnostic fields alone.
            "eligible_for_acceptance": False,
            "tag": self.tag.hex,
            "boot_id": str(self.boot),
            "epoch": self.epoch,
            "link_baud": first,
            "observed": n,
            "without_lock": missed,
        }

    def collect(self, *, trace=None, paged=False, diagnostic=False):
        return self._collect(trace, paged, diagnostic, False)

    def _collect(self, trace, paged, diagnostic, terminal):
        with self._guard:
            require(self.ready and not self.used, "spent capture")
            self.used = True
        try:
            self._identity()
            require(self._with_stages != "slot" or terminal, "C3 requires terminal observation")
            require(
                type(diagnostic) is bool
                and (not diagnostic or (paged is True and self._with_incident)),
                "M2W4 requires paged incident capture",
            )
            require(
                not (diagnostic and self._with_voltage), "incompatible voltage mode"
            )
            result = window.collect_idle(
                self.controller,
                self.clock,
                trace=trace,
                with_consume=True,
                capture=self,
                paged=paged or self.__origin.client is not None,
                diagnostic=diagnostic,
            )
            if self.__origin.stop.is_set():
                raise RuntimeError("controller stopped")
            if diagnostic:
                self._identity()
                return result  # Never set _board or enable export.
            if self._with_incident:
                rows = result["incident"]["decoded"]
                self._incident = dict(rows, rows=tuple(rows["rows"]))
            if self._with_voltage:
                # Keep the original words even if the caller edits its display copy.
                self._blocks = tuple(
                    map(
                        tuple,
                        (
                            result["rt"],
                            result["words"],
                            result["consume"]["words"],
                            result["capture"]["words"],
                            result["incident"]["words"],
                            result["voltage"]["words"],
                        ),
                    )
                )
            if self._with_timing:
                self._timing = tuple(result["timing"]["words"])
            if self._segment_links is not None:
                self._segments = tuple(result["segments"]["words"])
            if self._with_stages:
                self._stages = tuple(result["stages"]["words"])
            if self._with_stages in ("refusal", "link", "query", "rx", "budget", "first", "slot"):
                self._refusal = tuple(result["refusal"]["words"])
            if self._with_stages in ("link", "query", "rx", "budget", "first", "slot"):
                self._link = tuple(result["link"]["words"])
            if self._with_stages in ("rx", "budget", "first", "slot"):
                self._rx = tuple(result["rx"]["words"])
            if self._with_stages in ("budget", "first", "slot"):
                self._budget = tuple(result["budget"]["words"])
            if self._with_stages in ("first", "slot"):
                self._first_budget = tuple(result["first_budget"]["words"])
            self._board = result["consume"]["words"].copy()
            return result
        finally:
            if not terminal or not hasattr(self, "_board"):
                self.close()

    def export(self, path):
        """Call only after joining producers. No arbitrary host bytes accepted."""
        if hasattr(self, "_attached"):
            self._terminal()
        require(hasattr(self, "_board"), "missing paired read")
        self._identity()
        self.check_epoch(self.controller)
        data = self.trace.seal()
        rows = host.decode(data)
        require(rows[0].epoch == self.epoch, "different recording epoch")
        joint = mcu.correlate(data, self._board)
        require(joint["matched"], "no common callback")
        if self._with_incident:
            joint["incident"] = incident.correlate(rows, self._incident)
        receipt = self.trace.export(path)
        self._identity()
        result = {
            "tag": self.tag.hex,
            "boot_id": str(self.boot),
            "host": receipt,
            "join": joint,
        }
        if self._with_voltage:
            result["voltage"] = {
                "blocks": list(map(list, self._blocks)),
                "epoch": self.epoch,
                "eligible_for_acceptance": False,
            }
            if self._with_timing:
                result["binding_reply"] = self._binding_reply.hex()
                result["voltage"]["timing"] = list(self._timing)
            if self._segment_links is not None:
                result["segments"] = list(self._segments)
            if self._with_stages:
                result["stages"] = list(self._stages)
            if self._with_stages in ("refusal", "link", "query", "rx", "budget", "first", "slot"):
                result["refusal"] = list(self._refusal)
            if self._with_stages in ("link", "query", "rx", "budget", "first", "slot"):
                result["link"] = list(self._link)
            if self._with_stages in ("rx", "budget", "first", "slot"):
                result["rx"] = list(self._rx)
            if self._with_stages in ("budget", "first", "slot"):
                result["budget"] = list(self._budget)
            if self._with_stages in ("first", "slot"):
                result["first_budget"] = list(self._first_budget)
            if self._preflight is not None:
                result["preflight"] = (self._preflight + self._nonce).hex()
            result["bundle_sha256"] = _digest(result)
        return result

    def attach_before_dispatch(self):
        """Caller holds callback delivery paused and the idle worker may already be waiting."""
        self._identity()
        c = self.controller
        with self._guard:
            require(
                self._with_timing and self.ready and not self.used,
                "not a fresh timed capture",
            )
            require(self.acquire(0.2), "attachment lock")
            try:
                self.check_epoch(c)
                require(self.epoch == self._early(), "late attachment")
                fence = c._m2_fence
                timer = c._m2_idle_clock
                require(
                    not hasattr(c, "_m2_trace")
                    and not hasattr(c, "_m2_terminal_returned")
                    and fence.signal is c.stop_event
                    and not fence.done
                    and not fence.active
                    and fence.owner is None
                    and not self.trace.count
                    and not hasattr(c, "_m2_published_trace")
                    and timer.c is c
                    and timer.slot is None
                    and timer.next_ns == 0
                    and timer.error is None
                    and timer.sends == 0,
                    "busy or reused controller",
                )
                fence.bind_terminal(c.bridge)
                self._attached = (fence, c.generation)
                c._m2_trace = self.trace
            finally:
                self.trace.lock.release()

    def collect_and_stop(self, *, trace=None, observe_terminal=False):
        """No join, file I/O or extra page before dispatch cancellation."""
        require(hasattr(self, "_attached"), "unattached trial")
        try:
            try:
                require(
                    type(observe_terminal) is bool
                    and (not observe_terminal or self._segment_links is not None),
                    "M2Z2 needs M2G2",
                )
                result = self._collect(trace, True, False, observe_terminal)
            finally:
                self.controller.stop()
            if observe_terminal:
                self._terminal_required = True
                returned = time.monotonic_ns()
                command = self._terminal(joined=False)
                if self._with_stages == "slot":
                    ordinal = self._slot.terminal.observation_ordinal(
                        self._blocks, self._segments, self._timing, self._with_stages)
                    self._slot_record = self._slot.drain_bound(
                        self.rpc, self._slot_stream, stop_return_ns=returned,
                        binding=self._binding_reply, preflight=self._preflight, nonce=self._nonce,
                        session=self._blocks[3][5], reconnects=self._blocks[3][6],
                        command=command, final=self._incident["final_tick"], ordinal=ordinal)
                    page = bytes.fromhex(self._slot_record["terminal"])
                    received = returned + self._slot_record["terminal_ns"]
                else:
                    page = self.rpc.terminal_page()
                    received = time.monotonic_ns()
                require(command == self._terminal(joined=False), "terminal changed")
                observe_page(
                    page,
                    self._blocks,
                    self._segments,
                    self._timing,
                    self._binding_reply,
                    self.tag.bytes,
                    self.startup,
                    command,
                    with_stages=self._with_stages,
                )
                self._terminal_record = {
                    "page": page.hex(),
                    "stop_return_ns": returned,
                    "page_return_ns": received,
                }
            # Check while the Bridge is live. Export follows intentional
            # shutdown and must not reinterpret a later connection.
            require(self._attached[0].terminal_current(self.controller.bridge),
                    "terminal transport changed")
            self._terminal_checked = True
            return result
        finally:
            self.close()

    def _terminal(self, *, joined=True):
        self._identity()
        c = self.controller
        self.check_epoch(c)
        require(
            hasattr(self, "_attached") and hasattr(self, "_board"),
            "missing attached capture",
        )
        fence, generation = self._attached
        require(
            (joined and getattr(self, "_terminal_checked", False))
            or fence.terminal_current(c.bridge),
            "terminal transport changed",
        )
        timer = c._m2_idle_clock
        worker = getattr(timer, "thread", None)
        require(
            timer.error is None
            and (not joined or worker is None or not worker.is_alive()),
            "idle worker not stopped",
        )
        require(
            c._m2_fence is fence
            and c._m2_trace is self.trace
            and fence.signal is c.stop_event
            and c.stop_event.is_set()
            and fence.done
            and not fence.failed
            and getattr(fence, "terminal_write", "unknown") in ("unknown", "complete")
            and not fence.active
            and c.generation == generation + 1
            and c.mode == "off"
            and not c.arm_pending
            and c.feedback
            and not c.feedback.enabled
            and getattr(c, "_m2_terminal_returned", None) == c.seq,
            "terminal notification return not recorded",
        )
        return c.seq

    def export_stopped(self, path, *, check_publish=None):
        """After producers join, publish the receipt and raw bytes as one new file."""
        import tempfile
        import zipfile
        from pathlib import Path

        path = Path(path)
        command = self._terminal()
        with self._guard:
            require(not getattr(self, "_published", False), "already published")
            with tempfile.TemporaryDirectory(dir=path.parent) as folder:
                raw = Path(folder) / "host.bin"
                receipt = self.export(raw)
                receipt["terminal"] = {
                    "command": command,
                    "notify_returned": True,
                    "peer_receipt_verified": False,
                    "mcu_consumption_verified": False,
                    "physical_release_verified": False,
                }
                if getattr(self._attached[0], "terminal_write", None) == "complete":
                    receipt["terminal"]["local_write"] = "complete"
                if getattr(self, "_terminal_required", False):
                    require(
                        hasattr(self, "_terminal_record"),
                        "terminal observation incomplete",
                    )
                    receipt["terminal_observation"] = self._terminal_record.copy()
                    if self._with_stages == "slot":
                        receipt["slot_drain"] = self._slot_record
                receipt.pop("bundle_sha256")
                receipt["bundle_sha256"] = _digest(receipt)
                tmp = Path(folder) / "pair"
                with tmp.open("xb") as out:
                    with zipfile.ZipFile(out, "w") as z:
                        z.write(raw, "host.bin")
                        z.writestr("receipt.json", json.dumps(receipt, allow_nan=False))
                    out.flush()
                    os.fsync(out.fileno())
                report = review_stopped(
                    tmp,
                    self.tag.hex,
                    str(self.boot),
                    startup=self.startup,
                    segment_links=self._segment_links,
                    with_stages=self._with_stages,
                    preflight=self._preflight,
                    require_observation=getattr(self, "_terminal_required", False),
                )
                require(command == self._terminal(), "terminal changed")
                if check_publish is not None:
                    check_publish()
                os.link(tmp, path)
                self._published = True
                return report


def terminal_evidence(record, previous):
    """A host-only receipt can prove neither delivery nor downstream action."""
    legacy = {"command", "notify_returned", "physical_release_verified"}
    downstream = {"peer_receipt_verified", "mcu_consumption_verified"}
    require(
        type(record) is dict
        and set(record) in (legacy, legacy | downstream, legacy | downstream | {"local_write"})
        and ("local_write" not in record or record["local_write"] == "complete")
        and type(record["command"]) is int
        and record["command"] == ((previous + 1) & window.MASK)
        and record["notify_returned"] is True
        and record["physical_release_verified"] is False
        and all(record.get(k, False) is False for k in downstream),
        "wrong terminal evidence",
    )
    return {**record, "peer_receipt_verified": False, "mcu_consumption_verified": False}


def observe_page(
    page, blocks, segments, timing, binding, tag, startup, command, *, with_stages=False
):
    if __package__:
        from . import m2_terminal_reader as reader
    else:
        import m2_terminal_reader as reader
    return reader.observation(
        page,
        blocks=blocks,
        segments=segments,
        timing=timing,
        binding=binding,
        tag=tag,
        startup=startup,
        command=command,
        with_stages=with_stages,
    )


def decode_segments(words, raw, rt, marker, tag, startup, links):
    g = readout.segments()
    g.marker_check(marker, raw, rt, tag, marker[5], marker[6])
    return g.decode(words, raw, rt, startup=startup, link_ids=links, session=marker[5])


def review_stopped(
    path,
    expected_tag,
    expected_boot,
    *,
    startup=None,
    segment_links=None,
    require_observation=False,
    with_stages=False,
    preflight=None,
):
    """External tag and Linux boot identity must come from the original binding."""
    import zipfile

    with zipfile.ZipFile(path) as z:
        require(
            z.namelist() == ["host.bin", "receipt.json"]
            and all(
                m.compress_type == zipfile.ZIP_STORED and m.file_size <= 64 * 1024**2
                for m in z.infolist()
            ),
            "unexpected archive layout",
        )
        receipt = json.loads(z.read("receipt.json"))
        raw = z.read("host.bin")
    require(
        receipt["tag"] == expected_tag and receipt["boot_id"] == expected_boot,
        "different trial",
    )
    require(
        ("segments" in receipt) == (startup is not None) == (segment_links is not None),
        "wrong segment mode",
    )
    require(
        readout.valid_stages(with_stages)
        and ("slot_drain" in receipt) == (with_stages == "slot")
        and ("rx" in receipt) == (with_stages in ("rx", "budget", "first", "slot"))
        and ("budget" in receipt) == (with_stages in ("budget", "first", "slot"))
        and ("first_budget" in receipt) == (with_stages in ("first", "slot"))
        and ("stages" in receipt) == bool(with_stages)
        and ("refusal" in receipt) == (with_stages in ("refusal", "link", "query", "rx", "budget", "first", "slot"))
        and ("link" in receipt) == (with_stages in ("link", "query", "rx", "budget", "first", "slot")),
        "wrong stage mode",
    )
    require(
        receipt.get("binding_reply")
        == readout.binding_bytes(
            bytes.fromhex(expected_tag), startup=startup, with_stages=with_stages
        ).hex(),
        "different MCU source or trial",
    )
    require((with_stages in ("query", "rx", "budget", "first", "slot")) == (preflight is not None), "preflight mode")
    require(
        ("preflight" in receipt) == (preflight is not None),
        "missing or extra preflight",
    )
    if preflight is not None:
        require(
            type(startup) is bytes
            and readout.startup_query(with_stages).identify(preflight) == startup,
            "wrong preflight startup",
        )
    report = review_voltage(receipt, raw, segment_links=segment_links)
    if preflight is not None:
        require(report["preflight"] == preflight.hex(), "different external preflight")
    require(
        "timing" in report and report["timing"]["no_sleep"] is not None,
        "current timing required",
    )
    sent = [r.command for r in host.decode(raw) if r.outcome == host.SENT]
    require(sent, "missing previous command")
    terminal = terminal_evidence(receipt["terminal"], sent[-1])
    require(
        type(require_observation) is bool
        and ((not require_observation and with_stages != "slot") or "terminal_observation" in receipt),
        "missing terminal observation",
    )
    if "terminal_observation" in receipt:
        record = receipt["terminal_observation"]
        require(
            startup is not None
            and type(record) is dict
            and set(record) == {"page", "stop_return_ns", "page_return_ns"},
            "invalid observation",
        )
        begin, end = record["stop_return_ns"], record["page_return_ns"]
        require(
            type(begin) is int and type(end) is int and 0 < begin <= end,
            "terminal observation clock",
        )
        report["terminal_observation"] = observe_page(
            bytes.fromhex(record["page"]),
            receipt["voltage"]["blocks"],
            receipt["segments"],
            receipt["voltage"]["timing"],
            bytes.fromhex(receipt["binding_reply"]),
            bytes.fromhex(expected_tag),
            startup,
            terminal["command"],
            with_stages=with_stages,
        )
        report["terminal_observation"]["stop_return_to_page_ns"] = end - begin
        if with_stages == "slot":
            extra = slot_drain()
            blocks = receipt["voltage"]["blocks"]
            rt, detail, consume, marker, ring, _ = blocks
            rows = incident.decode(ring, marker, window.decode(detail, rt)["attempts"],
                                   mcu.decode(consume))
            ordinal = extra.terminal.observation_ordinal(
                blocks, receipt["segments"], receipt["voltage"]["timing"], with_stages)
            report["slot_drain"] = extra.archived(
                receipt["slot_drain"], raw, observation=record, marker=marker, incident=rows,
                ordinal=ordinal, binding=bytes.fromhex(receipt["binding_reply"]),
                preflight=preflight, nonce=bytes.fromhex(receipt["preflight"])[212:],
                command=terminal["command"], budget=report["budget"])
    source = readout.SOURCE_ID
    if startup is not None:
        rt, detail, _, marker, _, _ = receipt["voltage"]["blocks"]
        report["segments"] = decode_segments(
            receipt["segments"],
            detail,
            rt,
            marker,
            bytes.fromhex(expected_tag),
            startup,
            segment_links,
        )
        source = readout.stage_source(with_stages)
    return dict(report, terminal=terminal, mcu_source=source.decode())
