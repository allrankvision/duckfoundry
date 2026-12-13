"""Count transitions into alarm bits in a copied UNO Q servo-feedback log."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


def analyze(data):
    active = {}
    transitions = []
    pending = {}
    records = padded = 0
    for line in data.splitlines():
        # The board log has NUL padding before some records. Never edit JSON bodies.
        padded += line.startswith(b"\x00")
        row = json.loads(line.lstrip(b"\x00"))
        records += 1
        if row["event"] == "monitor_started":
            active = {}
            pending.clear()
        if row["event"] != "servo_alarm_changed":
            continue
        codes = row["alarm_codes"]
        for motor, event in list(pending.items()):
            if not codes.get(motor, 0) & 2:
                event["clear_seq_delta"] = (row["seq"] - event["seq"]) & 0xffffffff
                event["enabled_at_clear"] = row["torque_enabled"]
                del pending[motor]
        for motor, code in codes.items():
            new = code & ~active.get(motor, 0)
            if not new:
                continue
            reply = row.get("replies", {}).get(motor, {})
            history = row.get("history_by_id", {}).get(motor, [])
            sample = history[-1] if history and history[-1][1] == row["seq"] else None
            transitions.append(dict(time=row["time"], seq=row["seq"], mode=row["mode"],
                                    enabled=row["torque_enabled"], online=row["online"],
                                    motor=int(motor), code=code, new_bits=new,
                                    bus_voltage_v=row.get("bus_voltage_v"),
                                    voltage_age_ms=row.get("voltage_age_ms"),
                                    reply=reply, target_deg=sample[2] if sample else None,
                                    actual_deg=sample[3] if sample else None))
            if new & 2:
                pending[motor] = transitions[-1]
        active = codes
    bit1 = [e for e in transitions if e["new_bits"] & 2]
    counts = Counter(str(e["motor"]) for e in bit1)
    return dict(sha256=hashlib.sha256(data).hexdigest(), records=records, nul_padded_lines=padded,
                scope="Observed alarm transitions only. No exposure or trial denominator.",
                bit1=dict(count=len(bit1), motors=len(counts), by_id=counts,
                          powered=sum(bool(e["enabled"]) for e in bit1),
                          cleared_next_frame=sum(e.get("clear_seq_delta") == 1 for e in bit1),
                          powered_both_frames=sum(e["enabled"] and e.get("clear_seq_delta") == 1
                                                  and e.get("enabled_at_clear") is True for e in bit1),
                          valid_replies=sum(e["reply"].get("kind") == "ok_with_alarm" for e in bit1)),
                transitions=transitions)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = analyze(args.log.read_bytes())
    with args.output.open("x") as output:
        json.dump(result, output, indent=2, allow_nan=False)
        output.write("\n")
    print(result["bit1"])
