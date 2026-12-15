"""Offline comparison of the latest latched HD-1910 fields with bus peers.

Legacy paired_bitN means field overlap. On duplicated replies the two
latched fields can come from different packets of the same read window.
"""
import argparse
import json
from pathlib import Path
from statistics import median

from m2_boot_survey import IDS
from m2_status_survey import decode


def duty(word):
    if word is None or type(word) is not int or not 0 <= word <= 2047 or (word & 1023) > 1000:
        return None
    return dict(raw=word, direction_bit=word >> 10, magnitude_pct=(word & 1023)/10)


def compare(s):
    if not 0 < s['alarms'] <= s['seq'] or not 0 < s['last'] <= s['seq'] or not 0 < s['alarm_mask'] <= 32767:
        raise ValueError("No consistent latched alarm")
    for name in ('header','status','alarm_voltage','alarm_temp'):
        if len(s[name]) != 15 or any(type(v) is not int or not 0 <= v <= 255 for v in s[name]):
            raise ValueError("Invalid alarm fields")
    if 'version' in s and s['version'] not in (2,3,4):
        raise ValueError("Unsupported snapshot")
    # In the original format missing register 65 was serialized as 255.
    # 'valid' describes a later poll and must not be used for an alarm.
    valid = (s['alarm_valid'] if 'version' in s else
             sum(1 << i for i, v in enumerate(s['status']) if v != 255))
    rows = []
    for i, motor in enumerate(IDS):
        present = bool(valid & (1 << i))
        header = s['header'][i]
        status = s['status'][i] if present else None
        if bool(header or status) != bool(s['alarm_mask'] & (1 << i)):
            raise ValueError("Inconsistent fault mask")
        if not s['alarm_mask'] & (1 << i):
            continue
        peers = {m:s['alarm_voltage'][j] for j,m in enumerate(IDS)
                 if valid & (1 << j) and not s['alarm_mask'] & (1 << j)}
        voltage = s['alarm_voltage'][i] if present else None
        center = median(peers.values()) if peers else None
        now = prev = None
        if 'version' in s:
            if present:
                now = duty(s['alarm_duty_raw'][i])
            if s['previous_valid'] & (1 << i):
                prev = duty(s['previous_duty_raw'][i])
        rows.append(dict(motor=motor, header=header, status=status,
                         paired_bit0=bool(header & 1 and status & 1) if present else None,
                         paired_bit1=bool(header & 2 and status & 2) if present else None,
                         voltage_dV=voltage, temp_C=s['alarm_temp'][i] if present else None,
                         peer_count=len(peers), peer_median_dV=center,
                         delta_dV=voltage-center if present and center is not None else None,
                         lower_peer_ids=[m for m,v in peers.items() if v < voltage] if present else None,
                         pwm=now, previous_pwm=prev))
    # Report only what is common to the last complete latched frame. A
    # voltage flag on all axes does not exclude a simultaneous encoder flag.
    voltage_only = len(rows) == len(IDS) and all(r['header'] == r['status'] == 1 for r in rows)
    return dict(seq=s['last'], alarm_frames=s['alarms'], latest_only=True,
                paired_bit_scope='latched_field_overlap_only',
                same_packet_verified=None,
                all_voltage_only=voltage_only,
                root_cause=None, hardware_clearance=False, motors=rows)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('capture',type=Path)
    raw = json.loads(cli.parse_args().capture.read_text())
    # An active fault can prevent the second unloaded setup window.
    if 'snapshot' in raw:
        snapshot = raw['snapshot']
    else:
        item = raw['last'] if 'last' in raw else raw['first']
        snapshot = decode(bytes.fromhex(item['packet']))
    print(json.dumps(compare(snapshot),indent=2,allow_nan=False))
