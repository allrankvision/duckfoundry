"""Extract the continuous torque-off interval ending at a specific MCU feedback frame."""
import math

from m2_boot_survey import IDS as MOTORS


def preceding_setup(frames, end):
    rows = []
    elapsed = 0
    for i in range(end, -1, -1):
        r = frames[i]
        if (r["epoch"] != frames[end]["epoch"] or r["enabled"] is not False
                or r["mask"] != 32767 or len(r["angles"]) != len(MOTORS)
                or not all(math.isfinite(x) for x in r["angles"])):
            raise ValueError("Missing continuous torque-off encoder feedback")
        if rows:
            if (rows[-1]["seq"] - r["seq"]) % 2**32 != 1:
                raise ValueError("Encoder sequence gap in torque-off interval")
            delta = (rows[-1]["sample_us"] - r["sample_us"]) % 2**32
            if not 0 < delta < 75000:
                raise ValueError("Encoder clock gap in torque-off interval")
            elapsed += delta
        rows.append(r)
        if elapsed >= 430000:
            return rows[::-1]
    raise ValueError("Less than 0.43 s of prior torque-off feedback")


def match_setup(status, trace):
    if list(trace["motor_ids"]) != list(status["motors"]) or list(status["motors"]) != list(MOTORS):
        raise ValueError("Motor order differs between capture and trace")
    frames = [r for r in trace["events"] if r["kind"] == "feedback"]
    matches = [i for i,r in enumerate(frames)
               if r["seq"] == status["mcu_seq"] and r["imu_us"] == status["bench_imu_us"]
               and r["command_seq"] == status["mcu_command_seq"] and r["angles"] == status["angles"]]
    if len(matches) != 1:
        raise ValueError("Status did not match one unique MCU feedback frame")
    rows = preceding_setup(frames, matches[0])
    return dict(session=trace["session"], motor_ids=trace["motor_ids"], events=rows)
