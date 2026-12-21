"""Conditional M2T1 timing bounds. No port, clock synchronization or device."""

import hashlib
import json
from pathlib import Path

import numpy as np
from m2_history_replay import clock, require, source

START, END = 3000, 183000
PS = clock.SCALE
PAD = clock.PAD_NS


# Grant 5% shorter 8N1 times, and subtract two more MCU microseconds per leg.
# No framing, torque command, read request, flush, scheduling or processing cost.
def floor_us(size, bps):
    require(type(bps) is int and bps > 0 and type(size) is int and size >= 0, "wire")
    return max(0, size * 10 * 950000 // bps - 2)


def anchors(sample, decoded, echo_sample, submit, up, down, read, ppm):
    """Each host stamp gives a one-sided constraint H(m) on the MCU timeline.

    H(sample+up) <= decode. H(echo-read-down) >= submit.
    Project the upper bounds onto each sample, check every lower bound.
    """
    require(
        0 <= ppm <= 100000
        and min(up, down, read) >= 0
        and len(sample) > 0
        and len(submit) == len(echo_sample) > 0
        and len(sample) == len(decoded)
        and np.all(np.diff(sample) > 0)
        and np.all(np.diff(decoded) > 0),
        "anchor order",
    )
    slow, fast = PS - ppm, PS + ppm
    at = sample + up
    due = echo_sample - down - read
    hi = (decoded + PAD) * 1000
    lo = (submit - PAD) * 1000
    # For t after an upper anchor use the fastest clock, before it the slowest.
    # Extremal upper envelope is itself rate-bounded. Test all lower anchors.
    prior = np.minimum.accumulate(hi - fast * at)
    later = np.minimum.accumulate((hi - slow * at)[::-1])[::-1]
    j = np.searchsorted(at, due, side="right")
    guard = np.int64(2**61)
    left = np.r_[guard, prior][j] + fast * due
    right = np.r_[later, guard][j] + slow * due
    gap = lo - np.minimum(left, right)
    return int(gap.max())


def decode_age(sample, decoded, up, ppm):
    """Floor on decode age in MCU us. Use only this or earlier callbacks."""
    fast = PS + ppm
    key = decoded * 1000 - fast * sample
    # Earlier decode was no earlier than its own sample + up. Elapsed host
    # time, reduced by both pads, needs at least elapsed / fast MCU time.
    return up + np.maximum(
        0, (key - np.minimum.accumulate(key) - 2 * PAD * 1000) // fast
    )


def check_inputs(folder, label):
    frames, _, events = source(folder, label)
    digests = json.loads((folder / "info.json").read_bytes())["sha256"]

    def tape(n, fmt):
        raw = (folder / f"tape{n}.bin").read_bytes()
        require(hashlib.sha256(raw).hexdigest() == digests[n], "changed tape")
        return np.frombuffer(raw, dtype=fmt)

    raw = tape(0, "<16u4,<2u8")
    tx = tape(1, "<5u4,<2u8")
    r = raw["f0"].astype("i8")
    use = (r[:, 0] >= START) & (r[:, 0] <= END)
    seq, sample, _, cmd, age = r[use, :5].T
    decoded = raw["f1"][use, 0].astype("i8")
    require(
        np.all(r[use, 7] == 225)
        and np.all(r[use, 8] == 32767)
        and len(seq) == len(frames) + 1,
        "inactive or incomplete",
    )
    j = np.flatnonzero(age == 0)
    controls = tx["f0"].astype("i8")
    k = np.searchsorted(controls[:, 0], cmd[j])
    require(
        len(k) == 90000
        and np.all(controls[k, 0] == cmd[j])
        and np.all(controls[k, 3] == 0),
        "echo",
    )
    submit = tx["f1"][k, 0].astype("i8")
    i = np.searchsorted(seq, controls[k, 1])
    keep = controls[k, 1] >= START
    require(
        np.all(seq[i[keep]] == controls[k[keep], 1]) and np.all(i[keep] < j[keep]),
        "source",
    )
    limits = json.loads((folder / "summary.json").read_bytes())["words"]
    peak = limits[19]
    require(
        np.all(np.diff(sample)[np.diff(seq) == 1] <= peak) and not any(limits[8:18]),
        "tick limit",
    )
    return seq, sample, decoded, cmd, j, submit, i, keep, peak, events


def review(folder, label):
    seq, m, h, cmd, j, submit, i, keep, peak, events = check_inputs(folder, label)
    # Last sample can't be the source of another recorded adoption.
    interval = np.r_[np.where(np.diff(seq) == 1, np.diff(m), peak), peak]
    output = []
    for ppm in (1500, 3000, 10000, 50000):
        for bps, reply_bytes in (
            (460800, 240),
            (1000000, 240),
            (2000000, 240),
            (2000000, 0),
        ):
            up = floor_us(240, bps)
            down = floor_us(80, bps)
            read = floor_us(reply_bytes, 1000000)
            excess = anchors(m, h, m[j], submit, up, down, read, ppm)
            item = {
                "ppm": ppm,
                "bps": bps,
                "reply_bytes": reply_bytes,
                "max_excess_ps": excess,
            }
            output.append(item)
            if excess > 0:
                continue
            floor = decode_age(m, h, up, ppm)
            # Strictly later only. A nonpositive bound gives no assurance.
            lag = floor + read - interval
            after = lag[i] > 0
            unreachable = lag[i] + down > 0
            observed = seq[j] == seq[i] + 1
            require(
                not np.any(unreachable & keep & observed),
                "observed adoption contradicts bound",
            )
            item.update(
                after_pick=int(np.count_nonzero(after & keep)),
                unreachable_next=int(np.count_nonzero(unreachable & keep)),
            )
            if label != "rt02":
                continue
            examples = []
            for f in (6954, 157154):
                (pos,) = np.flatnonzero((seq[i] == f) & keep)
                x = i[pos]
                require((f + 1 in events) == (f == 157154), "refusal mismatch")
                a = np.argmin(h[: x + 1] * 1000 - (PS + ppm) * m[: x + 1])
                examples.append(
                    {
                        "source": f,
                        "anchor": int(seq[a]),
                        "anchor_us": int(m[x] - m[a]),
                        "host_delta_ns": int(h[x] - h[a]),
                        "callback_floor_us": int(floor[x]),
                        "next_sample_ceiling_us": int(interval[x]),
                        "pick_ceiling_us": int(interval[x] - read),
                        "after_pick_floor_us": int(lag[x]),
                        "host_to_dispatch_ns": int(submit[pos] - h[x]),
                        "command": int(cmd[j[pos]]),
                        "taken": int(seq[j[pos]]),
                    }
                )
            item["examples"] = examples
    return {
        "commands": len(j),
        "in_window": int(keep.sum()),
        "first_refusals": events,
        "conditions": output,
        "hardware_clearance": False,
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "runs"
    print(
        json.dumps(
            {
                label: review(
                    root / f"m2-controller-20261219-p0-{batch}" / "probe01", label
                )
                for label, batch in [("rt01", "rt"), ("rt02", "rt02")]
            },
            indent=2,
        )
    )
