"""Correlate servo status transitions with same-cycle voltage and torque edges."""


def summarize_servo_alarms(events, motor_ids):
    """Summarize observed alarm transitions over the archived buffer, including pre-roll."""
    voltages = {}
    for event in events:
        if event.get("kind") == "edge_voltage":
            key = (event["epoch"], event["seq"], event["sample_us"])
            if key in voltages or len(event["volts"]) != len(motor_ids):
                voltages[key] = None
            else:
                voltages[key] = event["volts"]
    alarms, pending = [], []
    previous = {}
    epoch = None
    usable = missing = 0
    for row in events:
        if row.get("kind") != "feedback":
            continue
        if row["epoch"] != epoch:
            previous.clear()
            pending.clear()
            epoch = row["epoch"]
        if row.get("enabled") is False:
            for alarm in pending:
                alarm["first_off_seq"] = row["seq"]
                alarm["first_off_delay_ms"] = ((row["sample_us"] - alarm["sample_us"]) % 2**32) / 1000
            pending.clear()
        codes = row.get("servo_errors")
        if not motor_ids or codes is None or len(codes) != len(motor_ids):
            missing += 1
            previous.clear()
            continue
        usable += 1
        for index, (motor, code) in enumerate(zip(motor_ids, codes)):
            if code and previous.get(motor) != code:
                alarm = dict(epoch=epoch, seq=row["seq"], sample_us=row["sample_us"],
                             motor_id=motor, raw_code=code, enabled=row["enabled"],
                             previous_code=previous.get(motor), first_off_seq=None,
                             first_off_delay_ms=None, tracking_error_deg=None)
                volts = voltages.get((epoch, row["seq"], row["sample_us"]))
                alarm["same_frame_voltage_v"] = volts[index] if volts else None
                alarm["same_frame_valid_voltages"] = sum(v is not None for v in volts or ())
                if row["mask"] & (1 << index):
                    alarm["tracking_error_deg"] = abs(row["targets"][index] - row["angles"][index])
                alarms.append(alarm)
                if row["enabled"]:
                    pending.append(alarm)
            previous[motor] = code
    return dict(scope="archived_feedback_including_pre_roll", diagnostic_frames=usable,
                frames_without_codes=missing, alarms=alarms)
