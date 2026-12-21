"""Causal bounds for two frozen M2T1 DISARM runs. No host/MCU epoch subtraction.

For a visible adoption, the Linux send call begins before the MCU samples
the echo. Each sample precedes Linux's post-decode timestamp. These are
inequalities, not clock synchronization measurements.
"""

import argparse
import hashlib
import json
import struct
from pathlib import Path

import numpy as np

# Digests of the actual archives used to establish timestamp semantics.
FILES = (
    "info.json",
    "summary.json",
    "detail.json",
    "clock.json",
    "host/controller.py",
    "host/posture_cockpit.py",
    "sketch/sketch.ino",
    "sketch/measured_seat_session.h",
)
PINS = {
    "rt01": [
        "39c854038679a1bc7bdb368de9890e5748db217a3431bd05383da167ad83841a",
        "64d04ed3fbc0a2613588d43417568ebd45733f0419477323ae33efe9451e85ac",
        "ca4d52b653bedbaea223f7e364ce08b58aca26a76f4a85395ec0831f90078fc1",
        "fe380461a004bde7423313449e3c2ddacac1d11a9d6fe3869883313230c591cb",
        "bfed16982a7edd3a36bdaf272e1219c4344e9d3559073be71b6153e08d2bdc82",
        "9046e35b80143ff295a0a9a1dffae896a611f15b5b02b2aff9515d68f0482db0",
        "cb4ce254fe312e3aec7402e1cc1d51f53aadb102706474223e30ad3d5d16df0c",
        "63caee5b58223e822b6ef90a4ee1ac9ef833cc582455cdd16dec4cab2637bca4",
    ],
    "rt02": [
        "fc17b5f56f9e53282b6d979112cb45cbfc89068802ad39b8155b8ad3b87de2db",
        "3d0d1bf209022031fe93299ea34d58103b6c2a554803559cf0a382c8f2db50ef",
        "bec262c5363becdb5802c54f5d79eae3c9909fb30b234fee66b0066e0cb960a0",
        "d6c8caf82cf7aa3edbef15a5eb507c8e41b18d2ea412bc9bbe6dfc88ca5ee218",
        "424f63fde2d544ac50ce6f9c7f28b40b2af57593438b19d045fe01a40e6c0ffa",
        "eb1a0b81cd48c48b450e55e698ede9c553599b10443a17fc397ccba38a85f7b2",
        "fd2d43fda3391bab7bea0c379ae63420e125814bdf8934d76ab8fc3877942cf5",
        "575db7e8a590ff6b851cec581692999d08e68c9369fcee6cf3c7a203585197c7",
    ],
}
PAD_NS = 4000
SCALE = 1_000_000  # ps per nominal MCU microsecond


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Bounds:
    """Ordered MCU samples with Linux [begin, decode] brackets, in integer ps."""

    def __init__(self, points, pad_ns=PAD_NS):
        require(type(pad_ns) is int and 0 <= pad_ns <= 10**6, "pad")
        rows = list(points)
        require(
            len(rows) >= 2
            and all(len(row) == 4 and all(type(v) is int for v in row) for row in rows),
            "integer anchors",
        )
        require(
            all(
                0 <= seq < 2**32 and 0 <= sample < 2**32 and 0 <= tx <= rx < 2**52
                for seq, sample, tx, rx in rows
            ),
            "anchor bounds",
        )
        self.pad_ns = pad_ns
        self.seq, self.m, self.tx, self.rx = np.array(rows, dtype=np.int64).T
        require(
            all(np.all(np.diff(col) > 0) for col in (self.seq, self.m, self.rx)),
            "unordered samples or wrap",
        )
        self.hi = (self.rx + pad_ns) * 1000
        # Zero is a missing lower anchor. The Linux monotonic clock is nonnegative.
        self.lo = np.maximum(self.tx - pad_ns, 0) * 1000

    def violation(self, ppm, fast):
        # Fast: a later lower bound exceeds the earlier upper bound plus
        # the maximum elapsed time. Slow: reverse the two inequalities.
        rate = SCALE + ppm
        high = self.hi - rate * self.m
        low = self.lo - rate * self.m
        if fast:
            deficit = low - np.minimum.accumulate(high)
            j = int(np.argmax(deficit))
            i = int(np.argmin(high[: j + 1]))
            host = int(self.lo[j] - self.hi[i])
        else:
            deficit = np.maximum.accumulate(low) - high
            j = int(np.argmax(deficit))
            i = int(np.argmax(low[: j + 1]))
            host = int(self.hi[j] - self.lo[i])
        if deficit[j] <= 0:
            return None
        return {
            "first": int(self.seq[i]),
            "last": int(self.seq[j]),
            "delta_us": int(self.m[j] - self.m[i]),
            "host_bound_ps": host,
            "excess_ps": int(deficit[j]),
            "tested_ppm": ppm,
        }

    def minimum(self):
        # With variable rate, satisfying all pairwise inequalities suffices:
        # the upper and lower cones intersect at every sample.
        def possible(p):
            return not self.violation(p, True) and not self.violation(-p, False)

        left, right = -1, 100000
        require(possible(right), "clock discontinuity or inconsistent records")
        while right - left > 1:
            mid = (left + right) // 2
            if possible(mid):
                right = mid
            else:
                left = mid
        return right

    def check_order(self, extra, ppm):
        """Feasibility of additional exact clock pairs under the same bounds.

        Propagate earliest and latest possible host readings in order. This
        checks clock constraints only, never a physical reconstruction.
        """
        require(type(ppm) is int and 0 <= ppm <= 100000, "rate")
        anchors = iter(sorted(extra))
        pending = next(anchors, None)

        def ordered():
            nonlocal pending
            for m, lo, hi in zip(self.m, self.lo, self.hi, strict=True):
                while pending and pending[0] <= m:
                    t, h = pending
                    require(
                        type(t) is int
                        and type(h) is int
                        and self.m[0] <= t <= self.m[-1]
                        and h > 0,
                        "extra timestamp",
                    )
                    yield t, 1000 * h, 1000 * h
                    pending = next(anchors, None)
                yield int(m), int(lo), int(hi)
            require(pending is None, "outside clock interval")

        points = ordered()
        prev, low, high = next(points)
        for sample, left, right in points:
            dt = sample - prev
            low = max(left, low + dt * (SCALE - ppm))
            high = min(right, high + dt * (SCALE + ppm))
            if low > high:
                return False
            prev = sample
        return True

    def project(self, stamp_ns, ppm):
        """Outward-rounded MCU microseconds for one Linux observation."""
        require(
            type(stamp_ns) is int
            and 0 < stamp_ns < 2**52
            and type(ppm) is int
            and 0 <= ppm <= 100000,
            "clock hypothesis",
        )
        require(
            not self.violation(ppm, True) and not self.violation(-ppm, False),
            "infeasible clock hypothesis",
        )
        # Use the sign of the host delta to choose the conservative rate.
        left = (stamp_ns - self.pad_ns) * 1000 - self.hi
        right = (stamp_ns + self.pad_ns) * 1000 - self.lo
        earliest = self.m + left // np.where(left >= 0, SCALE + ppm, SCALE - ppm)
        latest = self.m - ((-right) // np.where(right >= 0, SCALE - ppm, SCALE + ppm))
        lo, hi = int(earliest.max()), int(latest.min())
        require(lo <= hi, "inconsistent timestamp")
        return lo, hi


def audit(root, label):
    def blob(name, digest):
        data = (root / name).read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, "changed archive " + name)
        return data

    archive = [
        blob(name, digest) for name, digest in zip(FILES, PINS[label], strict=True)
    ]
    info, summary, detail, clock = map(json.loads, archive[:4])
    require(
        info["format"] == "M2T1"
        and not info["error"]
        and info["hardware_clearance"] is False,
        "trace type",
    )
    m = summary["words"]
    require(
        m == detail["words"]
        and m[0] == 0x4D324C31
        and m[3:7] == [180001, 90000, 3000, 183000]
        and not any(m[8:18]),
        "control summary",
    )

    def tape(index, fmt):
        raw = blob(f"tape{index}.bin", info["sha256"][index])
        require(len(raw) == info["bytes"][index], "tape length")
        result = {}
        prev = -1
        for row in struct.iter_unpack(fmt, raw):
            require(row[0] > prev, "tape sequence")
            result[row[0]] = row
            prev = row[0]
        return result

    rx = tape(0, "<16I2Q")
    tx = tape(1, "<5I2Q")
    missing = sorted(set(range(3000, 183001)) - rx.keys())
    require(
        missing == ([157155] if label == "rt02" else [])
        and m[36] == clock["words"][12]
        and clock["words"][13] - clock["words"][14] == len(missing),
        "unexpected gap",
    )
    anchors = []
    prev = rx[2999][3]
    adopted = 0
    for seq, r in rx.items():
        if not 3000 <= seq <= 183000:
            continue
        new = r[4] == 0
        require(
            r[3] == prev + int(new) and not any(r[9:16]) and r[16] <= r[17],
            "echo integrity",
        )
        prev = r[3]
        start = 0
        if new:
            _, source, sample, mode, _, start, end = tx[prev]
            require(
                mode == 0
                and source < seq
                and rx[source][1] == sample
                and rx[source][17] <= start <= end,
                "wrong command source",
            )
            adopted += 1
        anchors.append((seq, r[1], start, r[16]))
    require(adopted == m[4] and prev == m[7], "missing adoption")
    bounds = Bounds(anchors)
    minimum = bounds.minimum()
    fast = bounds.violation(minimum - 1, True)
    slow = bounds.violation(minimum - 1, False)
    result = {
        "samples": len(anchors),
        "adoptions": adopted,
        "pad_ns": PAD_NS,
        "plus_1000ppm_contradiction": bounds.violation(1000, True),
        "minimum_symmetric_ppm": minimum,
        "fast": fast,
        "slow": slow,
        "fixed_rate_excluded": bool(fast and slow),
        "hardware_clearance": False,
    }
    if missing:
        n = missing[0]
        first, after = rx[n - 1], rx[n + 1]
        origin = first[1]
        delta = after[1] - origin
        require(
            after[4] == 0 and tx[after[3]][1] == n - 1 and m[19] < delta <= 2 * m[19],
            "gap anchors",
        )
        result["gap_sample_relative_us"] = [delta - m[19], m[19]]
        # Deliberately place the previous decode and subsequent dispatch on
        # either side of the entire feasible missing-sample interval. No
        # observations are added to the real tape.
        result["clock_only_scenarios"] = []
        decode_to_send_ns = tx[after[3]][5] - first[16]
        result["decode_to_dispatch_ns"] = decode_to_send_ns
        step = (decode_to_send_ns + 500) // 1000
        for delay in (8500, 16000):
            pairs = [
                (origin + delay, first[16]),
                (origin + delay + step, tx[after[3]][5]),
            ]
            result["clock_only_scenarios"].append(
                {
                    "ppm": 1500,
                    "prior_decoded_us": delay,
                    "dispatch_begin_us": delay + step,
                    "feasible": bounds.check_order(pairs, 1500),
                }
            )
        result["host_relative_us"] = {}
        for ppm in (1500, 3000, 10000):
            result["host_relative_us"][ppm] = {
                key: [v - origin for v in bounds.project(stamp, ppm)]
                for key, stamp in (
                    ("prior_decoded", first[16]),
                    ("dispatch_begin", tx[after[3]][5]),
                )
            }
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("runs", type=Path)
    args = cli.parse_args()
    print(
        json.dumps(
            {
                name: audit(
                    args.runs / f"m2-controller-20261219-p0-{suffix}" / "probe01", name
                )
                for name, suffix in (("rt01", "rt"), ("rt02", "rt02"))
            },
            indent=2,
        )
    )
