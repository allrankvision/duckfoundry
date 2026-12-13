"""Summarize HD-1910 evidence without connecting to a robot or clearing faults."""
from pathlib import Path
import csv
import json
from m2_alarm_history import analyze
from m2_boot_survey import decode


def summarize(folder):
    packet = json.loads((folder/'boot.json').read_text())
    if packet.get('boot_only') is not True:
        raise ValueError('Missing boot snapshot provenance')
    motors = decode(bytes.fromhex(packet['packet']))
    missing = {key: [field for field, value in data.items() if value is None]
               for key, data in motors.items() if None in data.values()}
    with (folder/'alarm-windows.csv').open() as file:
        rows = list(csv.DictReader(file))
    windows = []
    for trial, motor in sorted({(r['trial'], r['servo_id']) for r in rows}):
        group = [r for r in rows if (r['trial'], r['servo_id']) == (trial, motor)]
        alarm, = [r for r in group if int(r['relative_us']) == 0]
        if not int(alarm['alarm']) & 2:
            raise ValueError('Expected a magnetic encoder alarm at the origin')
        following = next((r for r in group if int(r['seq']) == (int(alarm['seq'])+1) % 2**32), None)
        windows.append(dict(trial=int(trial), motor=int(motor),
                            voltage_v=float(alarm['same_frame_voltage_v']) if alarm['same_frame_voltage_v'] else None,
                            next_off_ms=int(following['relative_us'])/1000 if following and
                            following['torque_enabled']=='False' else None,
                            next_alarm=int(following['alarm']) if following else None))
    history = analyze((folder/'events.jsonl').read_bytes())
    return dict(history=history['bit1'], windows=windows, missing_boot_fields=missing,
                boot={k: sorted({v[k] for v in motors.values() if v[k] is not None})
                      for k in ('fw_major','fw_minor','model_major','model_minor','temperature_c',
                                'decivolts','torque','phase','status')},
                limits='A clean boot cannot clear a previous loaded alarm or establish its cause.')


if __name__ == '__main__':
    print(json.dumps(summarize(Path(__file__).parent/'fixtures'/'m2-encoder'), indent=2))
