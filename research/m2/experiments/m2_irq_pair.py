"""Offline UNO Q callback comparison. Never establishes independent shutdown.

Board ticks include the zero origin and quiescent end. External markers
must independently bracket the same callbacks in order. Calibration bounds
the relative rate error (ppm of observer interval) and per-marker uncertainty
including quantization, instrumentation latency and start/end placement.
Capture identity, calibration and completeness require independent review.
"""
import argparse
import json
from pathlib import Path


def _check(ok, reason):
    if not ok:
        raise ValueError(reason)


def _uint(n):
    return type(n) is int and 0 <= n < 2**64


def compare(board, observer):
    _check(type(board) is dict and type(observer) is dict, "records")
    capture = board.get("capture")
    _check(type(capture) is str and capture.strip() and
           capture == observer.get("capture"), "unpaired capture")
    _check(board.get("closed") is True and board.get("invalid") is False
           and type(board.get("hz")) is int and board["hz"] == 160000000,
           "board clock or closure")
    n = board.get("calls")
    _check(_uint(n) and n <= 256, "capacity")
    ticks = board.get("ticks")
    _check(type(ticks) is list and len(ticks) == n + 2 and all(map(_uint, ticks))
           and ticks[0] == 0 and all(a <= b for a, b in zip(ticks, ticks[1:])),
           "board timeline")
    source = observer.get("source")
    _check(source in ("synthetic", "external") and board.get("source") == source
           and observer.get("complete") is True and _uint(observer.get("lost"))
           and observer["lost"] == 0, "incomplete or mixed source")
    ppm, error = observer.get("rate_ppm"), observer.get("marker_error_ns")
    calibration = observer.get("calibration")
    _check(type(calibration) is str and calibration.strip() and _uint(ppm)
           and ppm < 1000000 and _uint(error), "calibration")
    markers = observer.get("markers_ns")
    _check(type(markers) is list and len(markers) == n + 2, "marker count")
    times = []
    for i, event in enumerate(markers):
        label = "start" if not i else "end" if i == n + 1 else "callback"
        _check(type(event) is list and len(event) == 2 and event[0] == label
               and _uint(event[1]) and (not times or times[-1] < event[1]),
               "marker order")
        times.append(event[1])

    # Check all intervals: a pause followed by catch-up can disappear in
    # the total, while small per-step discrepancies can accumulate.
    worst = None
    adjacent = []
    for i in range(n + 1):
        for j in range(i + 1, n + 2):
            dt = times[j] - times[i]
            cycles = ticks[j] - ticks[i]
            # One cycle = 25/4 ns. Do not round before comparing.
            delta = 4 * dt - 25 * cycles
            excess = abs(delta) * 1000000 - 4 * (dt * ppm + 2000000 * error)
            row = dict(indices=[i, j], observer_ns=dt, board_cycles=cycles,
                       observer_minus_board_ns=delta / 4,
                       outside_bounds=excess > 0)
            if j == i + 1:
                adjacent.append(row)
            if worst is None or excess > worst[0]:
                worst = excess, row
    return dict(capture=capture, source=source, calls=n,
                calibration=calibration, rate_ppm=ppm, marker_error_ns=error,
                repeated_callbacks=sum(a == b for a, b in zip(ticks[1:-2], ticks[2:-1])),
                outside_bounds=worst[0] > 0, worst_interval=worst[1],
                adjacent=adjacent, independent_stop_verified=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("observer", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(json.loads(args.board.read_bytes()),
                             json.loads(args.observer.read_bytes())), indent=2))
