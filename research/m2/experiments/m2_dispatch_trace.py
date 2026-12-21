"""Opt-in observer for one pinned Bridge 0.5.0 offline connection."""

import struct
import time


def observe(bridge, method, *, last=3063, packed=None, watch=None):
    # Installed before connect. Only this disposable instance is instrumented.
    dispatcher = bridge._connection._dispatcher
    submit = dispatcher.submit
    rows = []

    def traced(handler, method_name, msgid, params):
        if method_name != method or msgid is not None:
            return submit(handler, method_name, msgid, params)
        seq, sample = struct.unpack_from("<II", params[0], 8)
        if not 3000 <= seq <= last:
            return submit(handler, method_name, msgid, params)
        if packed is not None:
            stamp = time.monotonic_ns()
            slot = packed.reserve(seq, sample, stamp)

            def begin(*args):
                packed.start(slot, time.monotonic_ns())
                return handler(*args)

            result = submit(begin, method_name, msgid, params)
            packed.complete(slot, result)
            if watch is not None:
                watch(seq, stamp)
            return result
        row = [method_name, seq, sample, None, None, None]
        rows.append(row)

        def invoke(*args):
            row[4] = time.monotonic_ns()
            return handler(*args)

        row[3] = time.monotonic_ns()
        row[5] = submit(invoke, method_name, msgid, params)
        if watch is not None:
            watch(seq, row[3])
        return row[5]

    dispatcher.submit = traced
    return packed if packed is not None else rows
